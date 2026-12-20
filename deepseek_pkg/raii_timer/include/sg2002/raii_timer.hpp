#pragma once

#include <chrono>
#include <cstdio>
#include <cstdint>
#include <limits>
#include <map>
#include <mutex>
#include <string>
#include <string_view>

namespace sg2002::profile {

// 每个同名作用域累计到一条统计中。时间单位统一使用毫秒。
struct ProfileEntry {
  std::uint64_t count = 0;
  double total_ms = 0.0;
  double min_ms = std::numeric_limits<double>::infinity();
  double max_ms = 0.0;
  double last_ms = 0.0;
};

namespace detail {

struct TransparentLess {
  using is_transparent = void;

  bool operator()(std::string_view lhs, std::string_view rhs) const noexcept {
    return lhs < rhs;
  }
};

}  // namespace detail

// 全局统计器。RAII 计时器析构时调用 record()，主循环按需调用
// print_and_reset()。互斥锁只保护统计表，不包含被测代码。
class Profiler final {
 public:
  static Profiler& instance() noexcept {
    static Profiler profiler;
    return profiler;
  }

  void record(const char* name, std::chrono::steady_clock::duration elapsed) noexcept {
    const double elapsed_ms =
        std::chrono::duration<double, std::milli>(elapsed).count();
    try {
      const std::lock_guard<std::mutex> lock(mutex_);
      auto it = entries_.find(name);
      if (it == entries_.end()) {
        it = entries_.emplace(name, ProfileEntry{}).first;
      }

      ProfileEntry& entry = it->second;
      ++entry.count;
      entry.total_ms += elapsed_ms;
      entry.min_ms = elapsed_ms < entry.min_ms ? elapsed_ms : entry.min_ms;
      entry.max_ms = elapsed_ms > entry.max_ms ? elapsed_ms : entry.max_ms;
      entry.last_ms = elapsed_ms;
    } catch (...) {
      // 计时不能影响业务流程；统计分配失败时直接忽略本次样本。
    }
  }

  // 打印当前统计，然后清零。按名称排序，便于跨次运行比较。
  void print_and_reset(std::FILE* out = stdout) {
    std::map<std::string, ProfileEntry, detail::TransparentLess> snapshot;
    {
      const std::lock_guard<std::mutex> lock(mutex_);
      snapshot.swap(entries_);
    }

    for (const auto& [name, entry] : snapshot) {
      if (entry.count == 0) continue;
      std::fprintf(out,
                   "%-30s n=%-6llu avg=%8.3f ms min=%8.3f ms "
                   "max=%8.3f ms last=%8.3f ms\n",
                   name.c_str(),
                   static_cast<unsigned long long>(entry.count),
                   entry.total_ms / static_cast<double>(entry.count),
                   entry.min_ms, entry.max_ms, entry.last_ms);
    }
    std::fflush(out);
  }

  void reset() noexcept {
    try {
      const std::lock_guard<std::mutex> lock(mutex_);
      entries_.clear();
    } catch (...) {
    }
  }

 private:
  Profiler() = default;

  std::mutex mutex_;
  std::map<std::string, ProfileEntry, detail::TransparentLess> entries_;
};

// RAII 作用域计时器。构造时开始，析构时自动记录；也可以调用 stop()
// 提前结束计时，重复调用是安全的。name 必须在本对象生命周期内有效，
// 常规用法是直接传字符串字面量。
class ScopedTimer final {
 public:
  explicit ScopedTimer(const char* name) noexcept
      : name_(name), start_(std::chrono::steady_clock::now()) {}

  ~ScopedTimer() { stop(); }

  ScopedTimer(const ScopedTimer&) = delete;
  ScopedTimer& operator=(const ScopedTimer&) = delete;

  void stop() noexcept {
    if (stopped_) return;
    stopped_ = true;
    Profiler::instance().record(name_,
                                std::chrono::steady_clock::now() - start_);
  }

 private:
  const char* name_;
  std::chrono::steady_clock::time_point start_;
  bool stopped_ = false;
};

}  // namespace sg2002::profile

#if defined(SG2002_PROFILING_DISABLED)
#define SG2002_PROFILE_SCOPE(name) ((void)0)
#else
#define SG2002_DETAIL_CONCAT_IMPL(lhs, rhs) lhs##rhs
#define SG2002_DETAIL_CONCAT(lhs, rhs) SG2002_DETAIL_CONCAT_IMPL(lhs, rhs)
#define SG2002_PROFILE_SCOPE(name)                                      \
  ::sg2002::profile::ScopedTimer SG2002_DETAIL_CONCAT(                  \
      _sg2002_scope_timer_, __LINE__)(name)
#endif
