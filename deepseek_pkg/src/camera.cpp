#include "sg2002/camera.hpp"

#include <chrono>
#include <cstdio>
#include <cstring>
#include <vector>
#include <opencv2/imgproc.hpp>

#include "cvi_sys.h"
#include "cvi_vi.h"
#include "sample_comm.h"
#include "sg2002/raii_timer.hpp"

extern "C" CVI_U8 gc4653_i2c_addr;

namespace sg2002 {
namespace {
// 当前板卡只使用一套相机输入，因此把 VI/VPSS 编号固定下来。
// 以后支持多相机时，这些值应移动到 Impl 中。
constexpr VI_PIPE kPipe = 0;
constexpr VI_CHN kViChn = 0;
constexpr VPSS_GRP kGroup = 0;
constexpr VPSS_CHN kChn = VPSS_CHN0;
constexpr int kWidth = 960;
constexpr int kHeight = 540;

PIXEL_FORMAT_E to_cvi_format(PixelFormat format) {
  return format == PixelFormat::Nv21 ? PIXEL_FORMAT_NV21
                                     : PIXEL_FORMAT_BGR_888;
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

// 统一打印 CVI 原始错误码，方便把上层 bool 失败和底层原因对应起来。
bool check(CVI_S32 ret, const char* action) {
  if (ret == CVI_SUCCESS) return true;
  std::fprintf(stderr, "%s failed: %#x\n", action, ret);
  return false;
}

// 按 sensor_test 的已验证顺序启动传感器、MIPI、VI Pipe 和 ISP。
// 这里不负责系统初始化和 VPSS；调用者会在 open() 中完成前后步骤。
bool start_vi(SAMPLE_VI_CONFIG_S* cfg, const SIZE_S& size) {
  if (!check(SAMPLE_COMM_VI_StartSensor(cfg), "start sensor")) return false;
  gc4653_i2c_addr = 0x29;
  for (int i = 0; i < cfg->s32WorkingViNum; ++i) {
    if (!check(SAMPLE_COMM_VI_StartDev(&cfg->astViInfo[i]), "start VI device")) return false;
  }
  if (!check(SAMPLE_COMM_VI_StartMIPI(cfg), "start MIPI") ||
      !check(SAMPLE_COMM_VI_SensorProbe(cfg), "probe sensor")) return false;

  VI_PIPE_ATTR_S attr{};
  attr.u32MaxW = size.u32Width;
  attr.u32MaxH = size.u32Height;
  attr.enPixFmt = PIXEL_FORMAT_RGB_BAYER_12BPP;
  attr.enBitWidth = DATA_BITWIDTH_12;
  attr.stFrameRate.s32SrcFrameRate = -1;
  attr.stFrameRate.s32DstFrameRate = -1;
  attr.bNrEn = CVI_TRUE;
  attr.enCompressMode = cfg->astViInfo[0].stChnInfo.enCompressMode;
  for (int i = 0; i < cfg->s32WorkingViNum; ++i) {
    SAMPLE_VI_INFO_S* info = &cfg->astViInfo[cfg->as32WorkingViId[i]];
    attr.bYuvBypassPath = SAMPLE_COMM_VI_GetYuvBypassSts(info->stSnsInfo.enSnsType);
    for (int j = 0; j < WDR_MAX_PIPE_NUM; ++j) {
      const int pipe = info->stPipeInfo.aPipe[j];
      if (pipe < 0 || pipe >= VI_MAX_PIPE_NUM) continue;
      if (!check(CVI_VI_CreatePipe(pipe, &attr), "create VI pipe") ||
          !check(CVI_VI_StartPipe(pipe), "start VI pipe") ||
          !check(CVI_VI_GetPipeAttr(pipe, &attr), "get VI pipe attributes")) return false;
    }
  }
  return check(SAMPLE_COMM_VI_CreateIsp(cfg), "create ISP") &&
         check(SAMPLE_COMM_VI_StartViChn(cfg), "start VI channel");
}
}  // namespace

// Impl 保存 CVI 原生对象和清理进度。close() 按相反顺序释放资源，
// 这些标志保证初始化中途失败时不会重复销毁尚未创建的对象。
struct Gc4653Camera::Impl {
  struct FrameMapping {
    CVI_U64 physical = 0;
    void* address = nullptr;
    CVI_U32 size = 0;
  };

  SAMPLE_VI_CONFIG_S vi{};
  PixelFormat format = PixelFormat::Bgr888;
  CVI_BOOL enabled[VPSS_MAX_PHY_CHN_NUM]{};
  std::vector<FrameMapping> frame_mappings;
  bool system = false;
  bool vi_started = false;
  bool group_started = false;
  bool bound = false;

  CVI_U8* mapped_plane(CVI_U64 physical, CVI_U32 size) {
    for (const auto& mapping : frame_mappings) {
      if (mapping.physical == physical && mapping.size == size) {
        return static_cast<CVI_U8*>(mapping.address);
      }
    }
    void* address = CVI_SYS_MmapCache(physical, size);
    if (!address) return nullptr;
    frame_mappings.push_back({physical, address, size});
    return static_cast<CVI_U8*>(address);
  }
};

Gc4653Camera::Gc4653Camera() : impl_(new Impl) {}
Gc4653Camera::~Gc4653Camera() { close(); delete impl_; }

bool Gc4653Camera::open(const CameraConfig& config) {
  SG2002_PROFILE_SCOPE("camera.open");
  if (config.format != PixelFormat::Bgr888 &&
      config.format != PixelFormat::Nv21) {
    std::fprintf(stderr, "unsupported camera pixel format\n");
    return false;
  }
  // 允许同一个对象重复 open；先清掉上一次可能残留的相机资源。
  close();
  impl_->format = config.format;
  const PIXEL_FORMAT_E pixel_format = to_cvi_format(config.format);
  SAMPLE_INI_CFG_S ini{};
  SIZE_S size{};
  PIC_SIZE_E picture{};
  {
    SG2002_PROFILE_SCOPE("camera.open.parse_config");
    if (!check(SAMPLE_COMM_VI_ParseIni(&ini), "parse sensor_cfg.ini") ||
        !check(SAMPLE_COMM_VI_IniToViCfg(&ini, &impl_->vi), "configure VI")) {
      return false;
    }
  }
  if (impl_->vi.astViInfo[0].stSnsInfo.enSnsType != GCORE_GC4653_MIPI_4M_30FPS_10BIT) {
    std::fprintf(stderr, "this camera module expects GC4653\n");
    return false;
  }
  CVI_VI_SetDevNum(ini.devNum);
  if (!check(SAMPLE_COMM_VI_GetSizeBySensor(
                 impl_->vi.astViInfo[0].stSnsInfo.enSnsType, &picture), "sensor size") ||
      !check(SAMPLE_COMM_SYS_GetPicSize(picture, &size), "picture size")) return false;

  // VPSS 直接产生调用者选择的格式，后续按需转换或直接送入编码器。
  VB_CONFIG_S vb{};
  vb.u32MaxPoolCnt = 1;
  vb.astCommPool[0].u32BlkSize = COMMON_GetPicBufferSize(
      size.u32Width, size.u32Height, pixel_format,
      DATA_BITWIDTH_8, COMPRESS_MODE_NONE, DEFAULT_ALIGN);
  vb.astCommPool[0].u32BlkCnt = 3;
  vb.astCommPool[0].enRemapMode = VB_REMAP_MODE_CACHED;
  if (!check(SAMPLE_COMM_SYS_Init(&vb), "initialize system")) return false;
  impl_->system = true;

  // 当前板端使用 VI 离线和 VPSS 在线模式，VPSS 输入来自 ISP。
  VI_VPSS_MODE_S vi_mode{};
  for (int i = 0; i < VI_MAX_PIPE_NUM; ++i) vi_mode.aenMode[i] = VI_OFFLINE_VPSS_ONLINE;
  VPSS_MODE_S vpss_mode{};
  vpss_mode.enMode = VPSS_MODE_DUAL;
  vpss_mode.aenInput[0] = VPSS_INPUT_MEM;
  vpss_mode.aenInput[1] = VPSS_INPUT_ISP;
  vpss_mode.ViPipe[0] = kPipe;
  {
    SG2002_PROFILE_SCOPE("camera.open.system_mode");
    if (!check(CVI_SYS_SetVIVPSSMode(&vi_mode), "VI/VPSS mode") ||
        !check(CVI_SYS_SetVPSSModeEx(&vpss_mode), "VPSS mode")) {
      close();
      return false;
    }
  }

  // 从这里开始底层已经可能创建了一半对象，失败时必须走 close() 清理。
  impl_->vi_started = true;
  {
    SG2002_PROFILE_SCOPE("camera.open.vi");
    if (!start_vi(&impl_->vi, size)) {
      close();
      return false;
    }
  }

  // 建立 960x540 输出通道，read() 会从该通道取帧。
  VPSS_GRP_ATTR_S group{};
  group.stFrameRate.s32SrcFrameRate = -1;
  group.stFrameRate.s32DstFrameRate = -1;
  group.enPixelFormat = pixel_format;
  group.u32MaxW = size.u32Width;
  group.u32MaxH = size.u32Height;
  group.u8VpssDev = 1;
offset
  VPSS_CHN_ATTR_S chn{};
  chn.u32Width = kWidth;
  chn.u32Height = kHeight;
  chn.enVideoFormat = VIDEO_FORMAT_LINEAR;
  chn.enPixelFormat = pixel_format;
  chn.stFrameRate.s32SrcFrameRate = -1;
  chn.stFrameRate.s32DstFrameRate = -1;
  chn.u32Depth = 1;
  chn.stAspectRatio.enMode = ASPECT_RATIO_NONE;
  impl_->enabled[kChn] = CVI_TRUE;

  // 先清理可能残留的组，再初始化、绑定 VB Pool、启动并绑定到 VI。
  CVI_VPSS_DestroyGrp(kGroup);
  {
    SG2002_PROFILE_SCOPE("camera.open.vpss");
    if (!check(SAMPLE_COMM_VPSS_Init(kGroup, impl_->enabled, &group, &chn), "VPSS init") ||
        !check(CVI_VPSS_AttachVbPool(kGroup, kChn, 0), "attach VB pool") ||
        !check(SAMPLE_COMM_VPSS_Start(kGroup, impl_->enabled, &group, &chn), "VPSS start")) {
      CVI_VPSS_DestroyGrp(kGroup);
      close();
      return false;
    }
  }
  impl_->group_started = true;
  if (!check(SAMPLE_COMM_VI_Bind_VPSS(kPipe, kViChn, kGroup), "bind VI to VPSS")) {
    close();
    return false;
  }
  impl_->bound = true;
  return true;
}

bool Gc4653Camera::read(Frame& out, int timeout_ms) {
  if (!impl_->bound) return false;
  SG2002_PROFILE_SCOPE("camera.read");

  // 这里得到的是驱动的硬件帧，函数结束前必须 Release。
  VIDEO_FRAME_INFO_S frame{};
  CVI_S32 get_ret = CVI_FAILURE;
  {
    SG2002_PROFILE_SCOPE("camera.read.wait_frame");
    get_ret = CVI_VPSS_GetChnFrame(kGroup, kChn, &frame, timeout_ms);
  }
  if (!check(get_ret, "get frame")) return false;
  // 用取到帧的时刻标记数据；它不是 sensor 曝光开始时间。
  const auto time = std::chrono::steady_clock::now();
  const auto& src = frame.stVFrame;
  bool copied = false;
  if (impl_->format == PixelFormat::Bgr888 &&
      src.enPixelFormat == PIXEL_FORMAT_BGR_888 &&
      src.u32Width == kWidth && src.u32Height == kHeight &&
      src.u32Length[0]) {
    // VB Pool 会循环复用少量物理缓冲。映射保留到 close()，避免每帧执行
    // mmap/munmap；每帧读取前只需要 invalidate 对应的 cache。
    CVI_U8* plane = nullptr;
    {
      SG2002_PROFILE_SCOPE("camera.read.map_frame");
      plane = impl_->mapped_plane(src.u64PhyAddr[0], src.u32Length[0]);
    }
    if (plane) {
      SG2002_PROFILE_SCOPE("camera.read.invalidate_cache");
      if (!check(CVI_SYS_IonInvalidateCache(
                     src.u64PhyAddr[0], plane, src.u32Length[0]),
                 "invalidate BGR frame cache")) {
        plane = nullptr;
      }
    }
    if (plane) {
      SG2002_PROFILE_SCOPE("camera.read.copy_bgr");
      out.image.create(kHeight, kWidth, CV_8UC3);
      copy_rows(plane, src.u32Stride[0], out.image.data, out.image.step,
                static_cast<std::size_t>(kWidth) * 3, kHeight);
      copied = true;
    }
  } else if (impl_->format == PixelFormat::Nv21 &&
             src.enPixelFormat == PIXEL_FORMAT_NV21 &&
             src.u32Width == kWidth && src.u32Height == kHeight &&
             src.u32Length[0] && src.u32Length[1]) {
    CVI_U8* y_plane = nullptr;
    CVI_U8* vu_plane = nullptr;
    {
      SG2002_PROFILE_SCOPE("camera.read.map_frame");
      y_plane = impl_->mapped_plane(src.u64PhyAddr[0], src.u32Length[0]);
      vu_plane = impl_->mapped_plane(src.u64PhyAddr[1], src.u32Length[1]);
    }
    if (y_plane && vu_plane) {
      SG2002_PROFILE_SCOPE("camera.read.invalidate_cache");
      if (!check(CVI_SYS_IonInvalidateCache(
                     src.u64PhyAddr[0], y_plane, src.u32Length[0]),
                 "invalidate NV21 Y cache") ||
          !check(CVI_SYS_IonInvalidateCache(
                     src.u64PhyAddr[1], vu_plane, src.u32Length[1]),
                 "invalidate NV21 VU cache")) {
        y_plane = nullptr;
        vu_plane = nullptr;
      }
    }
    if (y_plane && vu_plane) {
      SG2002_PROFILE_SCOPE("camera.read.copy_nv21");
      out.image.create(kHeight * 3 / 2, kWidth, CV_8UC1);
      copy_rows(y_plane, src.u32Stride[0], out.image.data, out.image.step,
                kWidth, kHeight);
      copy_rows(vu_plane, src.u32Stride[1], out.image.ptr(kHeight),
                out.image.step, kWidth, kHeight / 2);
      copied = true;
    }
  }
  {
    SG2002_PROFILE_SCOPE("camera.read.release_frame");
    CVI_VPSS_ReleaseChnFrame(kGroup, kChn, &frame);
  }
  if (!copied) std::fprintf(stderr, "unexpected VPSS frame or mapping failure\n");
  if (copied) {
    out.format = impl_->format;
    out.width = kWidth;
    out.height = kHeight;
    out.timestamp_us = std::chrono::duration_cast<std::chrono::microseconds>(
        time.time_since_epoch()).count();
  }
  return copied;
}

void Gc4653Camera::close() {
  SG2002_PROFILE_SCOPE("camera.close");
  // 严格按照“解绑 -> 停止 VPSS -> 停止 VI/ISP -> 退出系统”的逆序清理。
  if (impl_->bound) {
    SAMPLE_COMM_VI_UnBind_VPSS(kPipe, kViChn, kGroup);
    impl_->bound = false;
  }
  if (impl_->group_started) {
    SAMPLE_COMM_VPSS_Stop(kGroup, impl_->enabled);
    CVI_VPSS_DestroyGrp(kGroup);
    impl_->group_started = false;
  }
  if (!impl_->frame_mappings.empty()) {
    SG2002_PROFILE_SCOPE("camera.close.unmap");
    for (const auto& mapping : impl_->frame_mappings) {
      CVI_SYS_Munmap(mapping.address, mapping.size);
    }
    impl_->frame_mappings.clear();
  }
  if (impl_->vi_started) {
    SAMPLE_COMM_VI_DestroyIsp(&impl_->vi);
    SAMPLE_COMM_VI_DestroyVi(&impl_->vi);
    impl_->vi_started = false;
  }
  if (impl_->system) {
    SAMPLE_COMM_SYS_Exit();
    impl_->system = false;
  }
}

cv::Mat to_bgr(const Frame& frame) {
  SG2002_PROFILE_SCOPE("image.to_bgr");
  if (frame.format == PixelFormat::Bgr888) return frame.image;
  cv::Mat bgr;
  if (frame.format != PixelFormat::Nv21 || frame.image.type() != CV_8UC1 ||
      frame.width <= 0 || frame.height <= 0 ||
      frame.image.rows != frame.height * 3 / 2 ||
      frame.image.cols != frame.width) {
    return bgr;
  }
  cv::cvtColor(frame.image, bgr, cv::COLOR_YUV2BGR_NV21);
  return bgr;
}

}  // namespace sg2002
