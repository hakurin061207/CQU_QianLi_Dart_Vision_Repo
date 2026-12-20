#include "sg2002/video_output.hpp"

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <thread>
#include <vector>
#include <opencv2/imgproc.hpp>

#include "cvi_sys.h"
#include "cvi_venc.h"
#include "rtsp.h"
#include "sg2002/raii_timer.hpp"

namespace sg2002 {
namespace {
constexpr VENC_CHN kEncoder = 0;

// RTSP 回调在库自己的线程执行，push() 在主线程执行。
struct RtspListener {
  VENC_CHN channel = kEncoder;
  std::atomic<bool> wait_for_idr{false};
};

// 保留底层返回码，避免上层只看到一个没有原因的 false。
bool check(CVI_S32 code, const char* what) {
  if (code == CVI_SUCCESS) return true;
  std::fprintf(stderr, "%s failed: %#x\n", what, code);
  return false;
}

void connected(const char*, void* arg) {
  // 新观看者需要参数集和 IDR 帧才能立刻解码。请求 IDR，并让 push()
  // 暂时不发送后续 P 帧，直到编码器产出下一个 IDR。
  auto* listener = static_cast<RtspListener*>(arg);
  listener->wait_for_idr.store(true, std::memory_order_release);
  CVI_VENC_RequestIDR(listener->channel, CVI_TRUE);
}

void copy_rows(const CVI_U8* src, std::size_t src_stride, CVI_U8* dst,
               std::size_t dst_stride, std::size_t row_bytes, int rows) {
  if (src_stride == row_bytes && dst_stride == row_bytes) {
    std::memcpy(dst, src, row_bytes * static_cast<std::size_t>(rows));
    return;
  }
  for (int row = 0; row < rows; ++row) {
    std::memcpy(dst + static_cast<std::size_t>(row) * dst_stride,
                src + static_cast<std::size_t>(row) * src_stride, row_bytes);
  }
}
}  // namespace

struct VideoOutput::Impl {
  VideoOutputConfig config;
  FILE* file = nullptr;
  CVI_RTSP_CTX* rtsp = nullptr;
  CVI_RTSP_SESSION* session = nullptr;
  RtspListener listener;
  std::vector<CVI_U8> sps;
  std::vector<CVI_U8> pps;
  bool encoder = false;
  bool receiving = false;
  bool rtsp_started = false;
  CVI_U64 physical = 0;
  void* virtual_address = nullptr;
  CVI_U32 stride = 0;
  CVI_U32 y_size = 0;
  CVI_U32 uv_size = 0;
};

VideoOutput::VideoOutput() : impl_(new Impl) {}
VideoOutput::~VideoOutput() { close(); }

bool VideoOutput::open(const VideoOutputConfig& config) {
  SG2002_PROFILE_SCOPE("video.open");
  close();
  // 只检查会导致底层无法工作的参数，不在正常路径上堆叠防御性分支。
  if (config.width <= 0 || config.height <= 0 || config.width % 2 ||
      config.height % 2 || config.fps <= 0 || config.bitrate_kbps <= 0 ||
      (config.h264_path.empty() && !config.rtsp) ||
      (config.rtsp && (config.rtsp_port <= 0 || config.rtsp_path.empty() ||
                       config.rtsp_path.size() >= 128))) {
    std::fprintf(stderr, "invalid video output configuration\n");
    return false;
  }
  impl_->config = config;

  // 复用一块 ION 连续物理内存：Y 平面 + 半高的交错 VU 平面。
  // stride 按 64 字节对齐，和硬件编码器要求一致。
  impl_->stride = (config.width + 63) & ~63U;
  impl_->y_size = impl_->stride * config.height;
  impl_->uv_size = impl_->stride * (config.height / 2);
  {
    SG2002_PROFILE_SCOPE("video.open.alloc_buffer");
    if (!check(CVI_SYS_IonAlloc(&impl_->physical, &impl_->virtual_address,
                                "sg2002-video", impl_->y_size + impl_->uv_size),
               "allocate video buffer")) {
      return false;
    }
  }

  // 创建 CBR H.264 编码通道。码率单位是 kbit/s。
  VENC_CHN_ATTR_S attr{};
  attr.stVencAttr.enType = PT_H264;
  attr.stVencAttr.u32PicWidth = config.width;
  attr.stVencAttr.u32PicHeight = config.height;
  attr.stVencAttr.u32MaxPicWidth = config.width;
  attr.stVencAttr.u32MaxPicHeight = config.height;
  attr.stVencAttr.u32BufSize = 2 * 1024 * 1024;
  attr.stVencAttr.bByFrame = CVI_TRUE;
  attr.stGopAttr.enGopMode = VENC_GOPMODE_NORMALP;
  attr.stGopAttr.stNormalP.s32IPQpDelta = 2;
  attr.stRcAttr.enRcMode = VENC_RC_MODE_H264CBR;
  attr.stRcAttr.stH264Cbr.u32Gop = config.fps;
  attr.stRcAttr.stH264Cbr.u32StatTime = 1;
  attr.stRcAttr.stH264Cbr.fr32DstFrameRate = config.fps;
  attr.stRcAttr.stH264Cbr.u32SrcFrameRate = config.fps;
  attr.stRcAttr.stH264Cbr.u32BitRate = config.bitrate_kbps;
  {
    SG2002_PROFILE_SCOPE("video.open.encoder");
    if (!check(CVI_VENC_CreateChn(kEncoder, &attr), "create H.264 encoder")) {
      close();
      return false;
    }
    impl_->encoder = true;
    VENC_RECV_PIC_PARAM_S recv{};
    recv.s32RecvPicNum = -1;
    if (!check(CVI_VENC_StartRecvFrame(kEncoder, &recv), "start H.264 encoder")) {
      close();
      return false;
    }
    impl_->receiving = true;
  }

  // 文件输出和 RTSP 都是编码器的下游；文件写失败会在这里立即暴露。
  if (!config.h264_path.empty()) {
    {
      SG2002_PROFILE_SCOPE("video.open.file");
      impl_->file = std::fopen(config.h264_path.c_str(), "wb");
      if (!impl_->file) {
        std::perror("open H.264 file");
        close();
        return false;
      }
    }
  }
  // RTSP 只负责发送已经编码好的 H.264，不单独占用相机取图循环。
  if (config.rtsp) {
    SG2002_PROFILE_SCOPE("video.open.rtsp");
    CVI_RTSP_CONFIG rtsp_config{};
    rtsp_config.port = config.rtsp_port;
    rtsp_config.maxConnNum = 4;
    if (CVI_RTSP_Create(&impl_->rtsp, &rtsp_config) != 0) { close(); return false; }
    CVI_RTSP_SESSION_ATTR session_attr{};
    session_attr.video.codec = RTSP_VIDEO_H264;
    session_attr.video.bitrate = config.bitrate_kbps * 1024;
    session_attr.reuseFirstSource = 1;
    session_attr.maxConnNum = 4;
    std::snprintf(session_attr.name, sizeof(session_attr.name), "%s", config.rtsp_path.c_str());
    if (CVI_RTSP_CreateSession(impl_->rtsp, &session_attr, &impl_->session) != 0) {
      close(); return false;
    }
    CVI_RTSP_STATE_LISTENER listener{};
    listener.onConnect = connected;
    listener.argConn = &impl_->listener;
    CVI_RTSP_SetListener(impl_->rtsp, &listener);
    if (CVI_RTSP_Start(impl_->rtsp) != 0) { close(); return false; }
    impl_->rtsp_started = true;
  }
  return true;
}

bool VideoOutput::push(const cv::Mat& bgr) {
  Frame frame;
  frame.format = PixelFormat::Bgr888;
  frame.image = bgr;
  frame.width = bgr.cols;
  frame.height = bgr.rows;
  return push(frame);
}

bool VideoOutput::push(const Frame& frame) {
  if (!impl_->receiving || frame.width != impl_->config.width ||
      frame.height != impl_->config.height) {
    return false;
  }
  const bool bgr = frame.format == PixelFormat::Bgr888 &&
                   frame.image.type() == CV_8UC3;
  const bool nv21 = frame.format == PixelFormat::Nv21 &&
                    frame.image.type() == CV_8UC1 &&
                    frame.image.rows == frame.height * 3 / 2 &&
                    frame.image.cols == frame.width &&
                    frame.image.isContinuous();
  if (!bgr && !nv21) return false;
  SG2002_PROFILE_SCOPE("video.push");

  const int width = frame.width, height = frame.height;
  const CVI_U64 frame_timestamp =
      frame.timestamp_us
          ? frame.timestamp_us
          : std::chrono::duration_cast<std::chrono::microseconds>(
                std::chrono::steady_clock::now().time_since_epoch()).count();
  auto* dst = static_cast<CVI_U8*>(impl_->virtual_address);
  if (bgr) {
    // 普通 OpenCV 处理路径保留 BGR -> I420 -> NV21 转换。
    cv::Mat i420;
    {
      SG2002_PROFILE_SCOPE("video.push.bgr_to_i420");
      cv::cvtColor(frame.image, i420, cv::COLOR_BGR2YUV_I420);
    }
    const auto* src = i420.ptr<CVI_U8>();
    {
      SG2002_PROFILE_SCOPE("video.push.pack_nv21");
      copy_rows(src, width, dst, impl_->stride, width, height);
      const auto* u = src + width * height;
      const auto* v = u + width * height / 4;
      auto* vu = dst + impl_->y_size;
      for (int row = 0; row < height / 2; ++row)
        for (int col = 0; col < width / 2; ++col) {
          vu[row * impl_->stride + 2 * col] = v[row * width / 2 + col];
          vu[row * impl_->stride + 2 * col + 1] = u[row * width / 2 + col];
        }
    }
  } else {
    // Camera 已经输出紧凑 NV21，直接复制两个平面即可。
    SG2002_PROFILE_SCOPE("video.push.copy_nv21");
    if (impl_->stride == static_cast<CVI_U32>(width)) {
      std::memcpy(dst, frame.image.data, impl_->y_size + impl_->uv_size);
    } else {
      const auto* y = frame.image.ptr<CVI_U8>();
      const auto* vu = y + width * height;
      copy_rows(y, width, dst, impl_->stride, width, height);
      copy_rows(vu, width, dst + impl_->y_size, impl_->stride, width,
                height / 2);
    }
  }
  auto* vu = dst + impl_->y_size;
  {
    SG2002_PROFILE_SCOPE("video.push.flush_ion");
    // CPU 写完 ION 内存后必须 flush cache，确保硬件看到最新像素。
    if (!check(CVI_SYS_IonFlushCache(impl_->physical, dst,
                                      impl_->y_size + impl_->uv_size),
               "flush input frame")) {
      return false;
    }
  }

  // 描述一帧物理连续图像，交给 VENC 硬件通道。
  VIDEO_FRAME_INFO_S video_frame{};
  auto& f = video_frame.stVFrame;
  f.u32Width = width;
  f.u32Height = height;
  f.enPixelFormat = PIXEL_FORMAT_NV21;
  f.enVideoFormat = VIDEO_FORMAT_LINEAR;
  f.enCompressMode = COMPRESS_MODE_NONE;
  f.enDynamicRange = DYNAMIC_RANGE_SDR8;
  f.enColorGamut = COLOR_GAMUT_BT709;
  f.u32Stride[0] = f.u32Stride[1] = impl_->stride;
  f.u32Length[0] = impl_->y_size;
  f.u32Length[1] = impl_->uv_size;
  f.u64PhyAddr[0] = impl_->physical;
  f.u64PhyAddr[1] = impl_->physical + impl_->y_size;
  f.pu8VirAddr[0] = dst;
  f.pu8VirAddr[1] = vu;
  // 相机时间戳和 CVI_RTSP_DATA::timestamp 都使用微秒，优先保留原始取帧时刻。
  f.u64PTS = frame_timestamp;
  {
    SG2002_PROFILE_SCOPE("video.push.venc_send");
    if (!check(CVI_VENC_SendFrame(kEncoder, &video_frame, 1000),
               "send frame to encoder")) {
      return false;
    }
  }

  // 同步取回该帧码流，再分别写文件和 RTSP；因此下一次 push 可以复用
  // 同一块输入内存，不会出现编码器还没读完就被覆盖的问题。
  profile::ScopedTimer get_stream_timer("video.push.venc_get_stream");
  for (int retry = 0; retry < 100; ++retry) {
    VENC_CHN_STATUS_S status{};
    if (!check(CVI_VENC_QueryStatus(kEncoder, &status), "query encoder")) return false;
    if (!status.u32CurPacks) {
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
      continue;
    }
    std::vector<VENC_PACK_S> packs(status.u32CurPacks);
    VENC_STREAM_S stream{};
    stream.pstPack = packs.data();
    stream.u32PackCount = packs.size();
    const CVI_S32 ret = CVI_VENC_GetStream(kEncoder, &stream, 1000);
    if (ret == CVI_ERR_VENC_BUF_EMPTY || ret == CVI_ERR_VENC_BUSY) continue;
    if (!check(ret, "get encoded stream")) return false;
    get_stream_timer.stop();

    // 缓存 SPS/PPS，并判断当前帧是否包含 IDR。pack 指针只在
    // ReleaseStream 前有效，所以参数集必须复制。
    bool has_sps = false;
    bool has_pps = false;
    bool has_idr = false;
    bool ok = true;
    {
      SG2002_PROFILE_SCOPE("video.push.collect_stream");
      for (CVI_U32 i = 0; i < stream.u32PackCount; ++i) {
        auto* bytes = stream.pstPack[i].pu8Addr + stream.pstPack[i].u32Offset;
        const auto size = stream.pstPack[i].u32Len - stream.pstPack[i].u32Offset;
        if (impl_->file && std::fwrite(bytes, 1, size, impl_->file) != size) ok = false;
        const auto type = stream.pstPack[i].DataType.enH264EType;
        if (type == H264E_NALU_SPS) {
          impl_->sps.assign(bytes, bytes + size);
          has_sps = true;
        } else if (type == H264E_NALU_PPS) {
          impl_->pps.assign(bytes, bytes + size);
          has_pps = true;
        } else if (type == H264E_NALU_IDRSLICE) {
          has_idr = true;
        }
      }
    }

    bool send_rtsp = impl_->rtsp != nullptr;
    if (send_rtsp && impl_->listener.wait_for_idr.load(std::memory_order_acquire)) {
      if (!has_idr) {
        send_rtsp = false;
      } else {
        impl_->listener.wait_for_idr.store(false, std::memory_order_release);
      }
    }

    // 一帧 H.264 可能由多个 pack 组成，RTSP 接口最多一次接收 8 段。
    // 如果新客户端接入后的 IDR 没有自带参数集，就先补上缓存的 SPS/PPS。
    if (send_rtsp) {
      SG2002_PROFILE_SCOPE("video.push.rtsp_write");
      CVI_RTSP_DATA data{};
      data.timestamp = frame_timestamp;
      bool rtsp_ok = true;
      auto add_block = [&data](const CVI_U8* bytes, CVI_U32 size) {
        if (!bytes || !size || data.blockCnt >= CVI_RTSP_DATA_MAX_BLOCK) return false;
        data.dataPtr[data.blockCnt] = const_cast<CVI_U8*>(bytes);
        data.dataLen[data.blockCnt] = size;
        ++data.blockCnt;
        return true;
      };

      if (!has_sps && !impl_->sps.empty())
        rtsp_ok = add_block(impl_->sps.data(), impl_->sps.size());
      if (rtsp_ok && !has_pps && !impl_->pps.empty())
        rtsp_ok = add_block(impl_->pps.data(), impl_->pps.size());
      for (CVI_U32 i = 0; rtsp_ok && i < stream.u32PackCount; ++i) {
        auto* bytes = stream.pstPack[i].pu8Addr + stream.pstPack[i].u32Offset;
        const auto size = stream.pstPack[i].u32Len - stream.pstPack[i].u32Offset;
        rtsp_ok = add_block(bytes, size);
      }
      if (rtsp_ok && CVI_RTSP_WriteFrame(impl_->rtsp, impl_->session->video, &data) != 0)
        rtsp_ok = false;
      ok = ok && rtsp_ok;
    }
    {
      SG2002_PROFILE_SCOPE("video.push.release_stream");
      CVI_VENC_ReleaseStream(kEncoder, &stream);
    }
    return ok;
  }
  std::fprintf(stderr, "encoder timed out\n");
  return false;
}

void VideoOutput::close() {
  SG2002_PROFILE_SCOPE("video.close");
  // 按“网络 -> 编码器 -> ION -> 文件”的逆序释放资源。
  if (impl_->rtsp) {
    if (impl_->rtsp_started) CVI_RTSP_Stop(impl_->rtsp);
    if (impl_->session) CVI_RTSP_DestroySession(impl_->rtsp, impl_->session);
    CVI_RTSP_Destroy(&impl_->rtsp);
    impl_->session = nullptr;
    impl_->rtsp_started = false;
  }
  if (impl_->receiving) CVI_VENC_StopRecvFrame(kEncoder);
  if (impl_->encoder) CVI_VENC_DestroyChn(kEncoder);
  impl_->receiving = impl_->encoder = false;
  if (impl_->virtual_address) {
    CVI_SYS_IonFree(impl_->physical, impl_->virtual_address);
    impl_->virtual_address = nullptr;
    impl_->physical = 0;
  }
  if (impl_->file) { std::fclose(impl_->file); impl_->file = nullptr; }
  impl_->sps.clear();
  impl_->pps.clear();
  impl_->listener.wait_for_idr.store(false, std::memory_order_release);
}

}  // namespace sg2002
