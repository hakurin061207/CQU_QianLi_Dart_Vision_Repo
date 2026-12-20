# fleet_ops — 四机产线运维工具箱（2026-12-05 验收第四轮沉淀）

> 用法约定：脚本一律走**脚本文件通道**（Write 工具直写 → scp 到目标机 → 远端 `bash <脚本>`）。
> 远程命令行里**不得出现明文 `pack_queue`**（pkill 字符类会命中自己的 ssh 会话，12-05 再犯一次 rc=255）。
> NUC：`ssh lenovo@<ip> "wsl -d <distro> -u root -- bash /mnt/d/<脚本>"`（NUC1 `192.168.137.28` / `Ubuntu-24.04`，NUC2 `192.168.138.50` / `Ubuntu`）。
> 桌面 WSL：`MSYS2_ARG_CONV_EXCL='*' wsl -d Ubuntu-24.04 -u root -- bash /mnt/d/...`。

| 脚本 | 用在哪 | 干什么 |
|---|---|---|
| `stop_all.sh` | 全部 | 停本机全部产线进程并报残留数（pkill 字符类断自匹配） |
| `ignite.sh <NP> <SLOTS> <PACK...>` | 全部 | 单队列点火；**已有队列则拒绝**（QUEUE-ALREADY-RUNNING），防双队列踩踏 |
| `deploy_shards.sh <shard.json...>` | NUC/桌面 | 把 /mnt/d 上的分片 JSON 装进本机 `sweep_packs/packs/` 并校验 |
| `repo_parity.sh` | 全部 | 仓库副本一致性：7 个关键脚本 md5 + 包定义 SURF 档 + git HEAD + 几何指纹 |
| `rate_probe.sh <PACK...>` | 全部 | 产线速率：CPU/内存 + 各组相邻 results.json 时间差（单例墙钟） |
| `bench_np.sh` / `bench_all.sh` | 全部 | foamRun 并行效率微基准（50 步取末 20 步 s/step；单槽各 NP + 双槽并发） |
| `export_tables.sh <OUT.tgz>` | 全部 | 导出本机全部 `*/table.csv`，桌面侧用 `collect.sh` 合并 |
| `p15_export.sh` | 桌面 WSL | 导出桌面 P15 结果（60s 前写完的 results.json），供 `wt_desktop_push.py` 回传 |
| `nuc_import_p15.sh` | NUC | 导入桌面回传的 P15 结果（只补缺不覆盖） |
| `q_export_p1415.sh` / `nuc_import_p1415.sh` | qianli → NUC | 同上，P14/P15 已完成例的转存 |
| `desktop_repo_sync.sh` | 桌面 WSL | 旧仓库副本挪开 → 浅克隆 `file:///mnt/d/WindTunnelSuite` → 校验 md5/SURF 档 |
| `desktop_quarantine.sh` | 桌面 WSL | 停产线并隔离带层毒配方的包目录 |

配套（在 `openfoam/airframe-sweep/sweep_packs/`）：`pack_audit.py`（包完整性审计/去重）、`results_import.py`（跨机结果只补缺导入）、`make_shards.py`（尾单分片生成）。

## 2026-12-05 实测口径（i5-14600KF / i7-1360P ×2，失速带 ET=1500）

| 机器 | 单槽最优 | 双槽实测 | 结论 |
|---|---|---|---|
| qianli | NP10 → 1.071 s/step（27.8 min/例） | NP9×2 → 2.60 | 单槽吞吐 +21% |
| NUC1 | NP8 → 1.300 s/step（33.5 min/例） | NP7×2 → 2.98 | 单槽 +15% |
| NUC2 | NP6 → 1.306 s/step（33.7 min/例） | NP6×2 → 2.91 | 单槽 +12% |

内存带宽是瓶颈，双作业互拖——**一律单槽**。`run_sweep_v2` 步数按 |α| 分档 600/1000/1500，估 ETA 必须按档算。
