cmake_minimum_required(VERSION 3.16)
project(sg2002_camera LANGUAGES C CXX)

# 单独构建本包时默认使用 Release。BGR 兼容路径和取流循环都会使用 SG2002
# 的 CPU，未开优化时实测帧率会明显下降。
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR AND
   NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_BUILD_RPATH_USE_ORIGIN TRUE)

set(_vendor "${CMAKE_CURRENT_SOURCE_DIR}/vendor/d4003")
set(_opencv "${CMAKE_CURRENT_SOURCE_DIR}/vendor/opencv")
set(SG2002_OPENCV_ROOT "${_opencv}" CACHE PATH "RISC-V OpenCV 4.5 installation")
# 使用 CACHE 变量，使 add_subdirectory() 之后父目录也能直接取出头文件路径。
set(SG2002_CAMERA_INCLUDE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/include"
    CACHE INTERNAL "SG2002 camera public include directory")

# RAII 计时器是独立外部包，同时通过 PUBLIC 链接暴露给相机包的使用者。
add_subdirectory(raii_timer)

# 对外暴露的库目标。外部项目只需要 add_subdirectory() 后链接
# sg2002::camera，就会自动获得公共头文件路径、OpenCV 和底层依赖。
add_library(sg2002_camera STATIC src/camera.cpp src/video_output.cpp)
# ini.c 单独成一个静态库，解决 libsample.a 与 ini_parse() 在静态链接时的
# 循环依赖，不能被合并回 sg2002_camera。
add_library(sg2002_ini STATIC "${_vendor}/include/inih/ini.c")
add_library(sg2002::camera ALIAS sg2002_camera)
target_include_directories(sg2002_camera
    PUBLIC
        $<BUILD_INTERFACE:${SG2002_CAMERA_INCLUDE_DIR}>
        $<INSTALL_INTERFACE:include>
        "${SG2002_OPENCV_ROOT}/include"
    PRIVATE
        "${_vendor}/include"
        "${_vendor}/include/isp"
        "${_vendor}/include/isp/sg200x"
        "${_vendor}/include/sample"
        "${_vendor}/include/old-kernel"
        "${_vendor}/rtsp/include/cvi_rtsp")
target_compile_options(sg2002_camera PRIVATE -mcpu=c906fdv -march=rv64imafdcv0p7xthead -mabi=lp64d -mno-ldd)

# 这些是匹配板端 d4003 镜像的静态中间件。使用 --start-group/--end-group
# 让链接器反复扫描这些库，以解决 CVI 中间件内部的相互引用。
set(SG2002_MIDDLEWARE_LIBS
    "${_vendor}/lib/libsample.a"
    "${_vendor}/lib/libsns_gc4653.a"
    "${_vendor}/lib/libvenc.a"
    "${_vendor}/lib/libvpu.a"
    "${_vendor}/lib/libsys.a"
    "${_vendor}/lib/libisp.a"
    "${_vendor}/lib/libisp_algo.a"
    "${_vendor}/lib/libae.a"
    "${_vendor}/lib/libawb.a"
    "${_vendor}/lib/libaf.a"
    "${_vendor}/lib/libcvi_bin.a"
    "${_vendor}/lib/libcvi_bin_isp.a")
target_link_libraries(sg2002_camera PUBLIC
    sg2002::raii_timer
    "-Wl,--start-group"
    "${_vendor}/rtsp/lib/libcvi_rtsp.a"
    "${_vendor}/rtsp/lib/libBasicUsageEnvironment.a"
    "${_vendor}/rtsp/lib/libgroupsock.a"
    "${_vendor}/rtsp/lib/libUsageEnvironment.a"
    "${_vendor}/rtsp/lib/libliveMedia.a"
    ${SG2002_MIDDLEWARE_LIBS} sg2002_ini "-Wl,--end-group"
    "${SG2002_OPENCV_ROOT}/lib/libopencv_imgproc.so"
    "${SG2002_OPENCV_ROOT}/lib/libopencv_core.so" atomic pthread m)
# 示例程序用于板端验证。单独构建本包时默认开启；被 add_subdirectory()
# 引入其他项目时默认关闭，避免外部项目无故多出一个可执行文件。
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
    set(_examples_default ON)
else()
    set(_examples_default OFF)
endif()
option(SG2002_BUILD_EXAMPLES "Build SG2002 camera examples" ${_examples_default})
if(SG2002_BUILD_EXAMPLES)
    add_executable(camera_demo examples/camera_demo.cpp)
    target_link_libraries(camera_demo PRIVATE sg2002::camera)
    set_target_properties(camera_demo PROPERTIES
        BUILD_RPATH "\$ORIGIN/../vendor/opencv/lib")
    add_executable(video_demo examples/video_demo.cpp)
    target_link_libraries(video_demo PRIVATE sg2002::camera)
    set_target_properties(video_demo PROPERTIES
        BUILD_RPATH "\$ORIGIN/../vendor/opencv/lib")
endif()
