cmake_minimum_required(VERSION 3.16)

# Header-only 外部包。外部项目也可以直接 add_subdirectory(raii_timer)
# 后链接 sg2002::raii_timer，不必引入整个相机包。
add_library(sg2002_raii_timer INTERFACE)
add_library(sg2002::raii_timer ALIAS sg2002_raii_timer)

target_compile_features(sg2002_raii_timer INTERFACE cxx_std_17)
target_include_directories(sg2002_raii_timer
    INTERFACE
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
        $<INSTALL_INTERFACE:include>)
