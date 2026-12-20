#pragma once

#include <memory>
#include <string>

#include "sg2002/camera.hpp"

namespace sg2002 {

// 视频输出配置。Camera 负责取图，VideoOutput 负责把 BGR 或 NV21 帧
// 编码成 H.264；同一份 H.264 码流可以同时写文件和发送 RTSP。
struct VideoOutputConfig {
  int width = 960;              // 输入帧和编码器输出的宽度
  int height = 540;             // 输入帧和编码器输出的高度
  int fps = 30;                 // 编码器目标帧率；实际帧率由 push() 调用频率决定
  int bitrate_kbps = 2048;      // 目标码率，单位 kbit/s；2048 约等于 2 Mbps
  std::string h264_path;        // 空字符串表示不写文件；文件是 H.264 裸码流
  bool rtsp = false;            // 是否启动 RTSP 服务
  int rtsp_port = 554;          // RTSP 端口
  std::string rtsp_path = "h264"; // 播放地址路径，即 rtsp://板卡IP:554/h264
};

// 视频输出工具。必须在 Camera::open() 之后打开，在 Camera::close() 之前
// 关闭。第一版采用同步接口，不创建内部队列；调用者每处理完一帧就 push 一次。
class VideoOutput final {
 public:
  VideoOutput();
  ~VideoOutput();
  VideoOutput(const VideoOutput&) = delete;
  VideoOutput& operator=(const VideoOutput&) = delete;

  // 创建编码器、ION 缓冲，并按配置打开文件或 RTSP。
  bool open(const VideoOutputConfig& config);

  // 提交一帧 BGR888 或 NV21 图像并同步取回对应 H.264 码流。
  // NV21 直接进入编码器，不做 CPU 颜色转换。
  bool push(const Frame& frame);

  // 兼容接口：把普通 cv::Mat 当作 BGR888 帧提交。
  bool push(const cv::Mat& bgr);

  // 停止 RTSP、编码器，释放 ION 缓冲并关闭文件。析构时自动调用。
  void close();

 private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace sg2002
