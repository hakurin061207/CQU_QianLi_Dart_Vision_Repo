# SG2002 RAII Timer

这是一个与相机功能无关的 header-only 外部计时包，目录和主包的 `include`
同级。代码中的 `RAII` 是资源获取即初始化；这里利用对象析构自动结束计时。

## 外部项目使用

```cmake
add_subdirectory(path/to/raii_timer)
target_link_libraries(my_target PRIVATE sg2002::raii_timer)
```

```cpp
#include "sg2002/raii_timer.hpp"

void run() {
  SG2002_PROFILE_SCOPE("module.run");
  // 被测代码
}
```

统计结果需要由主循环定期输出：

```cpp
sg2002::profile::Profiler::instance().print_and_reset();
```

输出包含每个模块的调用次数 `n`、平均值 `avg`、最小值 `min`、最大值
`max` 和最近一次耗时 `last`，单位都是毫秒。

需要提前结束计时时，可以显式命名计时器：

```cpp
sg2002::profile::ScopedTimer timer("network.request");
send_request();
timer.stop();
```

主包 `sg2002::camera` 已经链接该接口目标，因此使用相机包的业务代码也可以
直接包含这个头文件。需要彻底关闭自动计时宏时，定义：

```cmake
target_compile_definitions(my_target PRIVATE SG2002_PROFILING_DISABLED)
```
