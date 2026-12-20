#pragma once

#include <cstdint>
#include <opencv2/core.hpp>

namespace sg2002 {

// 相机输出布局。格式在 open() 时确定，读取过程中不会逐帧切换。
enum class PixelFormat {
  Bgr888, // cv::Mat 为 CV_8UC3，每行 BGR 字节交错
  Nv21,   // cv::Mat 为 CV_8UC1，Y 平面后接交错 VU 平面
};

struct CameraConfig {
  PixelFormat format = PixelFormat::Bgr888;
};

// 一帧图像。read() 成功返回后，image 的数据由 cv::Mat 自己管理，
// 不再引用 VPSS 的硬件缓冲区，因此可以安全地用于后续处理和保存。
// Nv21 时 image 为紧凑布局：rows = height * 3 / 2，cols = width；
// 前 height 行是 Y，后 height / 2 行是 VU。
struct Frame {
  PixelFormat format = PixelFormat::Bgr888;
  cv::Mat image;
  int width = 0;
  int height = 0;
  std::uint64_t timestamp_us = 0; // 取到帧时的单调时钟（微秒），不是曝光时刻
};

// BGR 帧直接返回自身；NV21 帧在调用时才转换成 BGR。
cv::Mat to_bgr(const Frame& frame);

// 相机基类只约定生命周期和取帧语义，不暴露 VI、VPSS、VENC 等底层类型。
// 调用顺序：open() -> read() ... -> close()。close() 可以重复调用。
class Camera {
 public:
  virtual ~Camera() = default;

  // 初始化传感器、ISP、VI 和 VPSS。成功后才能调用 read()。
  virtual bool open(const CameraConfig& config = CameraConfig()) = 0;

  // 阻塞等待一帧图像，timeout_ms 为毫秒。返回 true 时 out 才有效。
  // 返回 false 可能表示超时，也可能表示相机管线已经不可用；当前实现会
  // 在 stderr 打印底层错误码，具体原因由底层日志提供。
  virtual bool read(Frame& out, int timeout_ms = 1000) = 0;

  // 停止并释放相机资源。重复调用应当是安全的。
  virtual void close() = 0;
};

// 当前板型的实现：GC4653 传感器、960x540 输出，读取
// /mnt/data/sensor_cfg.ini。后续如果要支持其他传感器，应新增实现类，
// 不要把传感器型号塞进这个公共基类。
class Gc4653Camera final : public Camera {
 public:
  Gc4653Camera();
  ~Gc4653Camera() override;
  Gc4653Camera(const Gc4653Camera&) = delete;
  Gc4653Camera& operator=(const Gc4653Camera&) = delete;

  bool open(const CameraConfig& config = CameraConfig()) override;
  bool read(Frame& out, int timeout_ms = 1000) override;
  void close() override;

 private:
  // Pimpl：把 CVI 结构体和平台细节留在 .cpp 中，避免污染公共头文件。
  struct Impl;
  Impl* impl_;
};

}  // namespace sg2002
