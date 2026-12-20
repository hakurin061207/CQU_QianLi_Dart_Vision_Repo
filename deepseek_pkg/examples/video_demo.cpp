#include <csignal>
#include <chrono>
#include <cstdio>
#include <cstring>

#include "sg2002/camera.hpp"
#include "sg2002/raii_timer.hpp"
#include "sg2002/video_output.hpp"

namespace {
volatile std::sig_atomic_t stop = 0;
void on_signal(int) { stop = 1; }
}

int main(int argc, char** argv) {
  sg2002::Gc4653Camera camera;
  sg2002::CameraConfig camera_config;
  camera_config.format = sg2002::PixelFormat::Nv21;
  if (!camera.open(camera_config)) return 1;

  sg2002::VideoOutputConfig cfg;
  cfg.h264_path = "/tmp/sg2002_video.h264";
  cfg.fps = 30;
  cfg.rtsp = argc > 1 && std::strcmp(argv[1], "--rtsp") == 0;
  sg2002::VideoOutput output;
  if (!output.open(cfg)) return 1;

  std::signal(SIGINT, on_signal);
  std::signal(SIGTERM, on_signal);
  sg2002::Frame frame;
  int frames = 0;
  const bool continuous = cfg.rtsp;
  const auto start = std::chrono::steady_clock::now();
  auto next_profile_report = start + std::chrono::seconds(2);
  while (!stop && (continuous || frames < 100)) {
    {
      SG2002_PROFILE_SCOPE("demo.video_iteration");
      if (!camera.read(frame)) continue;
      // NV21 帧直接进入编码器，不在 CPU 上做颜色空间转换。
      if (!output.push(frame)) {
        std::fprintf(stderr, "video push failed\n");
        break;
      }
      ++frames;
    }
    if (std::chrono::steady_clock::now() >= next_profile_report) {
      sg2002::profile::Profiler::instance().print_and_reset();
      next_profile_report =
          std::chrono::steady_clock::now() + std::chrono::seconds(2);
    }
  }
  const double seconds = std::chrono::duration<double>(
      std::chrono::steady_clock::now() - start).count();
  std::printf("encoded frames: %d, average fps: %.2f\n",
              frames, seconds > 0.0 ? frames / seconds : 0.0);
  output.close();
  camera.close();
  sg2002::profile::Profiler::instance().print_and_reset();
  return frames ? 0 : 1;
}
