# CV181X TDL_SDK 示例实测说明

## 1. 各目录分别是什么

- `sdk_package/host-tools/`：宿主机上的交叉编译工具链。
- `sdk_package/sophpi/`：芯片系统 SDK 源码及构建产物。
- `sdk_package/sophpi/tdl_sdk/`：深度学习算法 SDK，示例程序在这里。
- `sdk_package/sophpi/tdl_sdk/sample/c/`：C API 示例。
- `sdk_package/sophpi/tdl_sdk/sample/cpp/`：C++ API 示例。
- `sdk_package/sophpi/tdl_sdk/sample/python/`：Python 绑定示例源码。
- `sdk_package/sophpi/tdl_sdk/install/CV181X.release/`：可直接在开发板运行的
  Release 安装包。
- `sdk_package/sophpi/tdl_sdk/install/CV181X/`：本机当前的 Debug 构建。
- `sdk_package/tdl_models/cv181x/`：模型仓库，模型不是 SDK 源码的一部分。

宿主机 `sdk_package` 挂载到开发板的 `/mnt/nfs_hakurin_ubuntu`。

## 测试图片从哪里来

需要明确：`tdl_sdk` 本身没有提供截图文档中的 `test_inputs/hand.jpg`。

- 人脸测试图 `obama1.jpg` 是工作区中已有的 CVIRuntime/TPU 示例资源：
  `sdk_package/sophpi/cviruntime/samples/samples_extra/data/obama1.jpg`。
- 人体姿态测试图 `pose_demo_2.jpg` 也来自同一示例资源目录：
  `sdk_package/sophpi/cviruntime/samples/samples_extra/data/pose_demo_2.jpg`。
- 这两张图在构建时也被复制到了
  `sdk_package/sophpi/install/soc_sg2002_wevb_riscv64_sd/tpu_musl_riscv64/cvitek_tpu_sdk/samples/samples_extra/data/`。
- 手部输入不是官方原图。它是从用户提供的文档截图
  `user_screenshot_with_reference_result.png` 中裁出的 `440x383` 区域，
  保存为 `input/hand_input.jpg`。

因此 `hand_input.jpg` 里原有截图中的红点仍然存在。这次验证证明了关键点
推理链路可以运行，但若要得到干净的可视化结果，应换成一张没有预先画点的
手部原图。

测试图片和结果均保存在本目录：

- `input/`：用户截图、派生出的手部输入图。
- `results/`：板端实际生成的人脸、人体关键点和手部关键点结果。

## 2. 先选哪一种接口

同一个推理引擎有三套语言接口，不需要同时使用：

- C：参数通常直接给 `.cvimodel` 完整路径，最适合第一次验证单个模型。
- C++：通常给 `tdl_models` 根目录，框架从 `model_factory.json` 自动找模型，
  适合组织完整流程。
- Python：同样属于高层接口，但当前 `CV181X.release` 没有安装 `tdl` 模块。

当前板端可以 `import cv2`，但 `import tdl` 会报：

```text
ModuleNotFoundError: No module named 'tdl'
```

所以现阶段先运行 C/C++ 示例。Python 示例可作为以后编写代码的参考，但当前
Python 绑定还需要额外的目标板依赖和编译步骤。

## 3. 必须使用 Release 包

当前板端运行 `install/CV181X` 的 Debug 包时，会出现：

```text
CVI_VB_SetConf failed
Assertion failed: false
```

原因是 Debug 构建把该非致命错误变成了 `assert`。同一份程序使用
`install/CV181X.release` 可以正常继续推理。因此板端实测命令统一使用：

```sh
cd /mnt/nfs_hakurin_ubuntu/sophpi/tdl_sdk/install/CV181X.release
set +u
. ./scripts/sample_envsetup.sh
set -u
```

Release 包仍会打印 `CVI_VB_SetConf failed`，但随后会继续工作。不要把
Debug 包的 `Assertion failed` 当成模型路径错误。

## 4. 截图中的 `sample_keypoints` 到底做什么

`sample_keypoints` 是“单模型关键点推理”：

1. `-m` 指定一个关键点 `.cvimodel`。
2. `-i` 指定一张已经裁剪好的手部、车牌或人体图片。
3. `-o` 指定标注结果图。

手部模型输出 21 个关键点。C 示例最终打印的是像素坐标；模型内部的
`TDLKeypoint` 比例坐标通常位于 `[0, 1]`，要乘图片宽高才变成像素坐标。

按当前目录结构，截图中的命令应改为：

```sh
MODELS=/mnt/nfs_hakurin_ubuntu/tdl_models

./bin/c/sample_keypoints \
  -m "$MODELS/cv181x/keypoint_hand_128_128_INT8_cv181x.cvimodel" \
  -i /root/tdl_board_test/input/hand_input.jpg \
  -o /root/tdl_board_test/output/hand_keypoints_c.jpg
```

## 5. 两类关键点示例的区别

`sample_keypoints`：

- 输入已经裁剪好的图片。
- 只需要一个关键点模型。
- 当前实测：板端成功输出 21 个手部关键点。

`sample_detect_keypoints`：

- 先运行目标检测，再在检测框内运行关键点模型。
- `-m` 要写两个模型，中间用英文逗号分隔。
- `-o` 要写两个输出，中间用英文逗号分隔。

```sh
./bin/c/sample_detect_keypoints \
  -m "$MODELS/cv181x/yolov8n_det_hand_384_640_INT8_cv181x.cvimodel,$MODELS/cv181x/keypoint_hand_128_128_INT8_cv181x.cvimodel" \
  -i /path/to/full_image.jpg \
  -o /path/to/detected.jpg,/path/to/crop
```

第二个输出是裁剪文件的前缀，例如 `crop0.jpg`、`crop1.jpg`。

当前 C 版 `sample_detect_keypoints` 对截图样例在裁剪阶段触发过 OpenCV ROI
边界异常，因此完整检测加关键点流程建议先使用下面已验证可运行的 C++ 示例。

## 6. C++ 手部完整流程

C++ 示例要求第一个参数是 `tdl_models` 的根目录，不是单个模型文件：

```sh
mkdir -p /tmp/hand_cpp
cd /tmp/hand_cpp

/mnt/nfs_hakurin_ubuntu/sophpi/tdl_sdk/install/CV181X.release/bin/cpp/sample_img_hand_keypoint_gesture \
  /mnt/nfs_hakurin_ubuntu/tdl_models \
  /root/tdl_board_test/input/hand_input.jpg
```

这个程序依次使用：

- `yolov8n_det_hand_384_640_INT8_cv181x.cvimodel`：检测手。
- `keypoint_hand_128_128_INT8_cv181x.cvimodel`：输出 21 个关键点。
- `cls_keypoint_hand_gesture_1_42_INT8_cv181x.cvimodel`：用 42 个坐标值识别手势。

输出文件写在当前工作目录：

- `hand_crop_0.jpg`
- `hand_keypoints_0_label_<类别>.jpg`

板端实测结果：

- 成功输出 21 个关键点。
- 识别为 `label: 8, score: 1.00`。
- 类别 8 是“二”手势。

## 7. 文档为什么和代码对不上

文档是概略教程，示例是持续更新的源码，两者不是逐项自动生成的：

- 文档把 `./sample_keypoints` 当作当前目录中的程序；实际可执行文件在
  `install/CV181X.release/bin/c/`。
- 文档中的 `./cv181x/keypoint_hand...` 是相对模型仓库的写法；实际要写完整路径。
- 文档中的 `test_inputs/hand.jpg` 是作者示例图片，不随 SDK 提供。
- `run.md` 里的 `sample_img_fd` 是旧示例名；当前源码使用
  `sample_img_face_detection`。
- C 示例接受完整模型路径；C++ 示例接受模型仓库根目录，再自动拼出
  `cv181x/<模型文件名>`。
- Python 示例的参数也不能照文档里的旧示例名逐字复制。

实际使用时以 `sample/<语言>/` 里的 `argc/argv` 和 Usage 输出为准。

## 8. 一键验证

开发板上已经放置了独立测试目录 `/root/tdl_board_test`。运行：

```sh
SDK_ROOT=/mnt/nfs_hakurin_ubuntu \
sh /root/tdl_board_test/tdl_board_smoke_test.sh \
  /root/tdl_board_test/input/hand_input.jpg
```

脚本会依次验证：

1. 人脸检测和画框。
2. YOLOv8 人体的 17 个关键点。
3. 手部检测、手部 21 个关键点和手势分类。

本目录中的 `results/` 保存了实际板端输出和 `run.log`。

## 9. 完整运行流程

### 宿主机

确认源码和模型位于 NFS 根目录：

```sh
ls /home/hakurin/dart_licheerv_nano/sdk_package/sophpi/tdl_sdk
ls /home/hakurin/dart_licheerv_nano/sdk_package/tdl_models/cv181x
```

### 开发板

```sh
ssh root@10.73.34.1

cd /mnt/nfs_hakurin_ubuntu/sophpi/tdl_sdk/install/CV181X.release
set +u
. ./scripts/sample_envsetup.sh
set -u
```

运行单模型手部关键点：

```sh
MODELS=/mnt/nfs_hakurin_ubuntu/tdl_models

./bin/c/sample_keypoints \
  -m "$MODELS/cv181x/keypoint_hand_128_128_INT8_cv181x.cvimodel" \
  -i /root/tdl_board_test/input/hand_input.jpg \
  -o /root/tdl_board_test/output/hand_keypoints_c.jpg
```

运行手部检测、关键点与手势分类完整流程：

```sh
mkdir -p /tmp/hand_cpp
cd /tmp/hand_cpp

/mnt/nfs_hakurin_ubuntu/sophpi/tdl_sdk/install/CV181X.release/bin/cpp/sample_img_hand_keypoint_gesture \
  /mnt/nfs_hakurin_ubuntu/tdl_models \
  /root/tdl_board_test/input/hand_input.jpg
```

## 10. 配置文件在哪里

| 用途 | 源码位置 | 安装后/运行位置 |
|---|---|---|
| 模型 ID 到模型文件名的映射 | `tdl_sdk/configs/model/model_factory.json` | `install/<平台>/configs/model/model_factory.json` |
| C 摄像头/应用 JSON | `tdl_sdk/sample/c/config/` | `install/<平台>/config/` |
| C++ 摄像头/应用 JSON | `tdl_sdk/sample/cpp/config/` | `install/<平台>/config/` |
| 板端动态库环境 | `tdl_sdk/scripts/envsetup.sh`、`sample_envsetup.sh` | `install/<平台>/scripts/` |
| 板级构建配置 | `sophpi/build/.config` | 由 `defconfig` 和 `menuconfig` 修改 |
| 模型文件 | `sdk_package/tdl_models/cv181x/` | 运行时直接读取 |

C++/Python 的 `get_model_from_dir()` 使用 `tdl_models` 根目录，再由
`model_factory.json` 拼出类似：

```text
tdl_models/cv181x/keypoint_hand_128_128_INT8_cv181x.cvimodel
```

C 示例通常把完整 `.cvimodel` 路径直接传给 `-m`。

如果只修改了模型 JSON，而且模型文件名没有变化，不需要重新编译。可快速同步到
当前板端 Release 包：

```sh
cd /home/hakurin/dart_licheerv_nano/sdk_package/sophpi/tdl_sdk
cp configs/model/model_factory.json \
  install/CV181X.release/configs/model/model_factory.json
```

## 11. 修改源码后如何编译

先确认芯片、板级配置和交叉编译环境：

```sh
cd /home/hakurin/dart_licheerv_nano/sdk_package/sophpi
source build/envsetup_soc.sh
defconfig sg2002_wevb_riscv64_sd
cd tdl_sdk
```

只修改了 `sample/c/*.c` 或 `sample/cpp/*.cpp`：

```sh
./build_tdl_sdk.sh sample
```

修改了 `src/`、`include/` 或 SDK 算法库：

```sh
./build_tdl_sdk.sh all
```

第一次完整构建，或芯片系统依赖也发生变化：

```sh
./build_tdl_sdk.sh CV181X
```

构建结果：

- 中间文件：`tdl_sdk/build/CV181X/`
- 新安装结果：`tdl_sdk/install/CV181X/`
- 新可执行文件示例：`tdl_sdk/install/CV181X/bin/c/sample_keypoints`

`build_tdl_sdk.sh sample` 和 `all` 默认写入 `install/CV181X`，不会覆盖当前
预置的 `install/CV181X.release`。因此重新编译后，板端应切换到新目录验证：

```sh
cd /mnt/nfs_hakurin_ubuntu/sophpi/tdl_sdk/install/CV181X
set +u
. ./scripts/sample_envsetup.sh
set -u
./bin/c/sample_keypoints -h
```

如果编译后程序异常，先不要删除整个构建目录。Doxygen/Debug 构建可能再次触发
前文提到的 `assert`，优先确认当前运行的是 Release/`SDKRelease` 产物。

修改后的宿主机文件通过 NFS 立即对开发板可见，一般不需要 `scp` 二进制文件。
但测试图片如果放在 `tdl_board_test/`（不在 NFS 挂载范围内），仍需要复制到
开发板，或在宿主机上单独挂载该目录。
