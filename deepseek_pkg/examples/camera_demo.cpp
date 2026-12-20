#include <csignal>
#include <chrono>
#include <cstdio>
#include <cstring>

#include "sg2002/camera.hpp"
#include "sg2002/raii_timer.hpp"

namespace {

volatile std::sig_atomic_t stop = 0;

void on_signal(int) { stop = 1; }

}  // namespace

int main(int argc, char** argv) {
  sg2002::Gc4653Camera camera;
  sg2002::CameraConfig config;
  if (argc > 1 && std::strcmp(argv[1], "--nv21") == 0) {
    config.format = sg2002::PixelFormat::Nv21;
  }
  if (!camera.open(config)) {
    return 1;
  }

  // Ctrl+C 后主循环退出，随后主动关闭相机，避免直接终止进程而跳过清理。
  std::signal(SIGINT, on_signal);
  std::signal(SIGTERM, on_signal);
  sg2002::Frame frame;
  auto next_profile_report = std::chrono::steady_clock::now() + std::chrono::seconds(2);
  while (!stop) {
    {
      SG2002_PROFILE_SCOPE("demo.camera_iteration");
      if (!camera.read(frame, 1000)) {
        continue;
      }

      // BGR 帧直接复用；NV21 帧只在这里按需转换。
      cv::Mat bgr = sg2002::to_bgr(frame);
      if (bgr.empty()) continue;
      std::printf("frame: %dx%d %s to BGR, time=%llu us\n",
                  frame.width, frame.height,
                  frame.format == sg2002::PixelFormat::Nv21 ? "NV21" : "BGR",
                  static_cast<unsigned long long>(frame.timestamp_us));

      // 后续 OpenCV 识别或画框直接使用 bgr。
    }
    if (std::chrono::steady_clock::now() >= next_profile_report) {
      sg2002::profile::Profiler::instance().print_and_reset();
      next_profile_report =
          std::chrono::steady_clock::now() + std::chrono::seconds(2);
    }
  }

  camera.close();
  sg2002::profile::Profiler::instance().print_and_reset();
  return 0;
}
