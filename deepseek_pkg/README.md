# SG2002 Camera / Video

这个外部包封装了 LicheeRV Nano 上已经验证可用的两条链路：

- `Gc4653Camera`：GC4653 相机取图，可在 `Bgr888` 和 `Nv21` 中选择输出。
- `VideoOutput`：接收统一 `Frame`，把 BGR 或 NV21 编码成 H.264；同一份
  码流可以同时写裸 H.264 文件和发送 RTSP。

模型推理、画框和其他业务逻辑放在包外。两条推荐链路分别是：

```text
Camera(NV21)::read() -> VideoOutput::push()
Camera(NV21)::read() -> to_bgr() -> OpenCV / 模型 / 画框
```

NV21 直接进入编码器时不做颜色转换。只有业务确实需要 OpenCV BGR 图像时，
才调用 `to_bgr()` 延后转换。

公共头文件只有两个：

```cpp
#include "sg2002/camera.hpp"
#include "sg2002/video_output.hpp"
```

## 编译

包内已经带好匹配板端镜像的 CVI 中间件、RTSP 库和 RISC-V OpenCV，不需要
宿主机另外安装这些依赖。必须使用 SG2002 的 RISC-V musl 交叉编译链：

```bash
cmake -S . -B build-sg2002 \
  -DCMAKE_TOOLCHAIN_FILE="$PWD/cmake/sg2002-toolchain.cmake" \
  -DCMAKE_BUILD_TYPE=Release
cmake --build build-sg2002 -j2
```

本包作为顶层项目时会默认选择 `Release`；被其他项目通过
`add_subdirectory()` 引入时，建议外层项目同样使用 Release。

## 相机

```cpp
sg2002::Gc4653Camera camera;
sg2002::CameraConfig config;
config.format = sg2002::PixelFormat::Bgr888; // 也可以选 Nv21
if (!camera.open(config)) {
  return 1;
}

sg2002::Frame frame;
if (camera.read(frame, 1000)) {
  cv::Mat bgr = sg2002::to_bgr(frame);
  // Bgr888 时 bgr 与 frame.image 共享数据；Nv21 时才执行转换。
}

camera.close();
```

`read()` 是阻塞式的引用输出接口。VPSS 帧会在函数返回前归还，返回的
`Frame` 已经有自己的图像内存。当前没有相机队列。

`Frame.image` 的布局由 `Frame.format` 决定：

- `PixelFormat::Bgr888`：`CV_8UC3`，尺寸为 `height x width`。
- `PixelFormat::Nv21`：`CV_8UC1`，尺寸为 `(height * 3 / 2) x width`；
  前 `height` 行是 Y，后 `height / 2` 行是交错 VU。

格式在 `open()` 时确定，运行过程中不会逐帧切换。相机默认仍是
`Bgr888`，避免破坏普通视觉程序；录制和推流建议显式选择 `Nv21`。

当前实现固定为 GC4653、`960x540`，配置文件为
`/mnt/data/sensor_cfg.ini`。VPSS 物理缓冲的映射会缓存到 `close()`，
CPU 每帧只需 invalidate cache 并复制到复用的 `cv::Mat`。板端 BGR 和 NV21
单独取图均可达到约 `30 fps`。

## H.264 文件与 RTSP

```cpp
sg2002::VideoOutputConfig config;
config.h264_path = "/tmp/camera.h264"; // 空字符串表示不写文件
config.rtsp = true;
config.rtsp_port = 554;
config.rtsp_path = "h264";
config.fps = 30;

sg2002::VideoOutput output;
if (!output.open(config)) {
  return 1;
}

// NV21 帧直接进入编码器；BGR 帧会走兼容转换路径。
output.push(frame);

// 兼容旧代码的 BGR cv::Mat 接口仍然保留：
// output.push(bgr);

output.close();
```

RTSP 播放地址：

```text
rtsp://10.73.35.1:554/h264
```

RTSP 库启动时会打印它自己识别到的板端地址；该地址不一定等于 USB 网卡
使用的地址。从宿主机连接时必须使用板子当前的实际 IP。

`VideoOutput` 第一版是同步单流实现：

- 调用一次 `push(frame)`，完成一帧编码并立即取回 H.264。
- 同一次编码结果可以同时写文件和发送 RTSP，不做二次编码。
- 没有内部线程、队列或丢帧策略；实际帧率由 `push()` 的调用频率决定。
- NV21 直接复制到 VENC 输入缓冲，不经过 `BGR -> I420 -> NV21`。
- 需要画框或 OpenCV 处理时使用 BGR 格式；NV21 画面不能由 `cv::Mat`
  直接按三通道绘制。
- `close()` 会按 RTSP、VENC、ION 缓冲、文件的逆序释放资源。

`h264_path` 指向的是裸 H.264 码流，不是 MP4。需要 MP4 时，可以先录制
裸流，再在宿主机封装：

```bash
ffmpeg -framerate 30 -i camera.h264 -c copy camera.mp4
```

宿主机拉取 RTSP：

```bash
ffmpeg -rtsp_transport tcp \
  -i rtsp://10.73.35.1:554/h264 \
  -t 10 -c copy rtsp_test.mp4
```

部分 ffmpeg 版本会提示首个参数集包
`Timestamps are unset in a packet`。后续视频帧的 PTS 正常递增，这个提示
不影响实时播放，也不会影响板端直接写出的 H.264 文件。

## 示例

```bash
./build-sg2002/camera_demo
./build-sg2002/camera_demo --nv21
./build-sg2002/video_demo
./build-sg2002/video_demo --rtsp
```

- `camera_demo`：默认以 BGR 取图，按 Ctrl+C 结束。
- `camera_demo --nv21`：以 NV21 取图，只在示例中调用 `to_bgr()`。
- `video_demo`：NV21 直接编码 100 帧到 `/tmp/sg2002_video.h264`。
- `video_demo --rtsp`：NV21 直接编码，并同时录制和启动 RTSP。

板端 `Release` 实测 NV21 直录路径的稳定循环约为 `33.2 ms`，对应约
`30 fps`。包含启动和退出的长时间 RTSP 运行平均约 `28 fps`。剩余的板端
主要开销是 NV21 从普通内存复制到 VENC ION 缓冲，平均约 `10 ms`。

如果在有 RTSP 客户端连接时从宿主机用 ffmpeg 拉流，当前 CVI RTSP/live555
客户端侧实测时间戳约为 `22 fps`。板端采集和编码循环仍保持约 `30 fps`；
这是后续需要单独优化的 RTSP 分发层，不是相机或 NV21 格式问题。

## 模块计时

独立的 header-only 计时包位于 `raii_timer/`，和主包的 `include/` 同级。
相机包已经通过 `sg2002::raii_timer` 将它暴露给外部项目。业务代码可以直接
给任意作用域计时：

```cpp
#include "sg2002/raii_timer.hpp"

{
  SG2002_PROFILE_SCOPE("model.inference");
  run_inference();
}  // 离开作用域时自动累计耗时

sg2002::profile::Profiler::instance().print_and_reset();
```

输出字段：

- `n`：调用次数。
- `avg/min/max/last`：平均、最小、最大和最近一次耗时，单位毫秒。

`camera_demo` 和 `video_demo` 每两秒打印并清零一次。板端 Release、NV21
直录且 RTSP 同时开启时，稳定阶段实测主要模块耗时约为：

| 模块 | 平均耗时 |
|---|---:|
| `demo.video_iteration` | 33.2 ms |
| `camera.read` | 18.7 ms |
| `camera.read.copy_nv21` | 0.8 ms |
| `camera.read.invalidate_cache` | 0.07 ms |
| `camera.read.wait_frame` | 17.8 ms |
| `camera.read.release_frame` | 0.05 ms |
| `video.push` | 14.5 ms |
| `video.push.copy_nv21` | 10.1 ms |
| `video.push.venc_get_stream` | 3.7 ms |
| `video.push.venc_send` | 0.33 ms |
| `video.push.collect_stream` | 0.13 ms |
| `video.push.rtsp_write` | 0.004 ms |
| `video.push.flush_ion` | 0.052 ms |

稳定阶段总循环约 `33.2 ms/帧`，对应约 `30 fps`。`camera.read.wait_frame`
约占 `17.8 ms`，这是视频编码之后等待下一张相机帧的正常 30 fps 节拍。

NV21 转 BGR 仍然较慢，板端实测约 `45-46 ms/帧`。因此：

- 纯录像和 RTSP 使用 NV21，完全跳过这个转换。
- 普通 OpenCV 视觉链路直接使用相机 `Bgr888`。
- `Camera(Nv21) + to_bgr()` 只适合必须消费 NV21 的低频任务，不建议放在
  30 fps 的主视觉循环中。

## 作为外部包使用

把整个 `deepseek_pkg` 复制到主项目，例如 `external/deepseek_pkg`：

```cmake
add_subdirectory(external/deepseek_pkg)
target_link_libraries(serial_test PRIVATE sg2002::camera)
```

业务源码直接包含：

```cpp
#include "sg2002/camera.hpp"
#include "sg2002/video_output.hpp"
```

`sg2002::camera` 是带 PUBLIC include 和链接依赖的 CMake target。链接它以后
不需要再手写 CVI、RTSP 或 OpenCV 的路径。

必须保留整个 `vendor` 目录，特别是 `vendor/opencv/lib`；OpenCV 是板端运行
依赖，只复制源码或头文件不能运行。被其他项目用 `add_subdirectory()` 引入
时，验证用示例默认关闭；本包作为顶层项目构建时示例默认开启。

如果把可执行文件和 `vendor` 放在板端任意目录，运行时需要让动态加载器找到
包内 OpenCV：

```bash
export LD_LIBRARY_PATH=/path/to/deepseek_pkg/vendor/opencv/lib:$LD_LIBRARY_PATH
```

旧项目如果不能按 target 链接，也可以在 `add_subdirectory()` 后使用：

```cmake
include_directories(${SG2002_CAMERA_INCLUDE_DIR})
```

但主项目仍必须使用 SG2002 交叉编译工具链，不能用宿主机
`/usr/bin/clang`、`/usr/bin/clang++` 或 `/usr/bin/c++` 来链接
`vendor/d4003` 中的 RISC-V 静态库。
