# 11-19~11-22 四机协同战役 — 事故与问题全账（给自己看）

> 按发现顺序整理。每条: 现象 → 真因 → 修复/处置 → 防线。加 ★ 的是"我的修复/操作本身引入的新问题"。

## A. 环境接入类 (NUC2)

| # | 现象 | 真因 | 处置 | 教训 |
|---|---|---|---|---|
| A1 | NUC2 SSH 装不上 (0x8024402c) | 校园网 Windows Update/FOD 不可达 | U 盘拷 OpenSSH 目录 | 离线机装件=本地介质 |
| A2 | System32\OpenSSH 覆盖报「拒绝访问」 | 属主 TrustedInstaller, 管理员也只读 | 装到 C:\OpenSSH | ★我改设计时仍撞——System32 永不碰 |
| A3 | .bat 双击后自提权循环, cmd 狂弹窗 | `net session` 提权判断在 NUC 上恒失败 | 换 `fltmc`+哨兵参数; 后改 vbs 壳 | 自提权链必须有终止条件 |
| A4 | NUC 上中文 README/PS1 乱码 | cmd 默认 GBK 读 UTF-8 | 全 ASCII + 英文说明 | 给别人的脚本=零中文零 BOM 依赖 |
| A5 | sshd 起不来 1053/7034 | 主机密钥属主=lenovo + 残留 lenovo ACE | **以 SYSTEM 身份 ssh-keygen -A 重生成** | icacls /grant:r 删不掉他人 ACE |
| A6 | sshd 秒死 0xC0000139 | 我从 25H2 台式机拷的 OpenSSH 二进制到 22H2 NUC | 用 NUC 本机 build 自带版 | 系统二进制不可跨版本拷贝 |
| A7 | wsl --update 经 SSH 报 1312 | AppX 安装要交互式会话 | 官方 wsl_update_x64.msi msiexec /qn | 内核 5.10.16; Store 版内核配收件箱 wsl.exe 报「容器不运行」|

## B. 数据传输类

| # | 现象 | 真因 | 处置 | 教训 |
|---|---|---|---|---|
| B1 | Copy-Item 跨两台 SMB 1.8MB/s | 小包同步读写 | 本机中转+大缓冲 36MB/s | 跨机大文件: 单跳直写或本机中转, 永不 SMB 双跳 |
| B2 | WSL 里 setsid nohup 后台被回收 | wsl.exe 客户端退出 → VM 无活跃客户端 | keepalive 客户端 + vmIdleTimeout=2147483647 | WSL 后台必须配 keepalive |
| B3 | scp 推 11.4G 需 16min | 限速 ~12MB/s | 可接受; bundle 走共享更快 | 大件优先 SMB 单跳 |

## C. 产线代码类 (★ = 我的修复引入的新雷)

| # | 现象 | 真因 | 处置 | 教训 |
|---|---|---|---|---|
| C1 | a0_b0 SIGFPE 全灭 | fvSolution p/U 0.9 过激 | →0.5 (`c5fef14`) | 治愈配方必须回灌模板, 不能只改 case 副本 |
| C2 | 四机 100% MESH FAILED | 模板缺 featureAngle (11-13 修复只在 qianli 没回灌主仓) | OF12 字典换代回灌 (`4edb703`) | **修复必须回灌主仓+分发, 否则四机=复制四个坑** |
| C3 | ★判重循环吃列名行炸脚本 | 我修 B1 用 printf %g, 列名行 "V" 喂进去报错+set -e 炸 | 跳过非数字行 (`5f78259`) | 加数据清洗时先想"输入行的所有形态" |
| C4 | ★run_pack 悬空管道 | 修 A1 时把 PACK_FAIL=0 插在 python3\| 管道后 | process substitution (`5f78259`) | 改 bash 管道结构时先画数据流图 |
| C5 | ★每包只跑第 1 组 (stdin 吞行) | while 循环体 (run_sweep 子进程) 继承并消费循环 stdin | 组行落盘 mktemp + done<file + </dev/null (`e565624`) | **bash 循环体内任何子进程都可能吃 stdin** |
| C6 | ★E1 守卫死代码 | OUT_CSV 默认赋值写在守卫之前, ${OUT_CSV+x} 恒真 | 守卫前置+删默认值 (`dd91b22`) | 守卫必须先于被守卫的赋值 |
| C7 | clone_case 裸跑 | 同上批遗漏 | CLONE FAILED 包裹 (`dd91b22`) | 五步链每步都要失败包裹 |
| C8 | endTime3000 误伤 P01 | run_solve 触发 SURF>=6 写宽 (roadmap 原意 FIN>=8) | 收窄 (`961bf46`) | 档位判定用真实特征键, 别用宽条件 |
| C9 | P02-P07 数据 partial 但"完成" | C5 的下游 (queue 以为包完成领下一包) | 三态 status+partial | 失败必须可见且阻断 |
| C10 | P02 组3 双簇 126%/P04 151% | **物理双稳态分岔** (非 bug): α±5×β±2.5-5 非对称组合 | verify 第7道关打标+LBM 时均为准 (`a0fcd56`) | 稳态 RANS 在分岔区物理不完备, LBM 时均才是正解。**【2026-12-05 更正：「LBM 时均为准」作废——当时 LBM 跑在残缺几何上（evt_137），分岔区真值待修复几何重跑；第 7 道关打标与降权照旧】** |
| C11 | residual_rel 假阳性高 | 取全体分量 max 比, 小分量 (CY/Cl) 过敏 | 只作热启动阀, 数据有效性看组内平滑性 | 判据要针对目标量, 别用聚合 max |

## D. 调度/运维类

| # | 现象 | 真因 | 处置 | 教训 |
|---|---|---|---|---|
| D1 | NUC2 03:18 重启 | **Windows Update 计划内重启** (MoUsoCoreWorker) | 活动时段+禁自动重启+暂停更新到 11-26 | 产线机必须关 WU 自动重启 |
| D2 | WSL VM 崩溃 ×4 (NUC2×2/NUC1×1/desktop×1) | NUC1 原本无 .wslconfig=默认 7.8G; 内存压力下 VM 级崩 | 各机 12-13GB+8G swap; 看门狗 10min | VM 崩溃 ≠ Windows 重启, onstart 管不到 |
| D3 | ★看门狗拉起三实例并发 | VM 冷启动窗口 pgrep 误判缺失 | mkdir 原子锁+锁存活性检查 | 幂等检查本身要防竞态 |
| D4 | ★pkill 自匹配杀自己 SSH | `pkill -f qianli_chain` 命中自身 cmdline | `[q]ianli_chain` 字符类 (再犯 11-19 记忆教训) | 同坑两踩, 已晋升永久防线 |
| D5 | NUC1 SSH 瞬时超时 | 双包满载瞬时拥塞 | 重试即可 | 先重试再诊断 |
| D6 | rowcount 偶发全 0 | VM 冷启动瞬间目录未挂载完 | 复查即正常 | 单次异常读数不算数, 要复测 |
| D7 | MSYS 路径假阴性 | `[ -f /d/... ]` 转换问题 | PowerShell Test-Path 才是真值 | Git Bash 判 Windows 路径存在性不可信 |
| D8 | Git Bash 无 python3 | 老环境特性 | WSL 内跑或 py -3 | 测试环境要与运行环境一致 |
| D9 | 本机定时任务闪 cmd 黑窗 | schtasks 直指 .bat | wscript vbs 壳 ×4 | 老手法 (11-01 J 系) 补齐全量 |

## E. 数据口径类

| # | 现象 | 真因 | 处置 | 教训 |
|---|---|---|---|---|
| E1 | CD -45% (0.139→0.076) | SURF 5→6 自动开 3 层边界层 (口径代差, 物理正确方向) | 口径定死入档+老表冷备 | 新老数据同格不同口径=必须断代 |
| E2 | ★几何入库假成功 | gitignore *.stl 全局规则静默吞掉 git add | negation+ls-files 验证 (`1b59cc5`) | **git add 无报错≠入库成功, 必须ls-files复验** |
| E3 | .git 1.3G | 84 件 2.84G poses JSON 被跟踪 | rm --cached 止血; filter-repo 留裁决 | 数据文件进库=慢性自杀 |
| E4 | Cm_α 缩水 0.55→0.08 | 边界层解析 (同 E1 口径) | 同 E1 | 力矩对近壁最敏感 |
| E5 | T1 精扫 V 域错位 | T1 跑的是 V20-25 老域, 主表已裁 V≤20 | 停掉归档 | 任务发车前先对域定义 |
| E6 | TA 锚定批超订阅 1.7x | 我发车 NP=17×2槽=34 rank/20核 | C 方案: T0.5 完后 NUC 加入分摊 | 发车前算 rank 总量 vs 核数 |

## F. 流程/协作类

| # | 现象 | 真因 | 处置 | 教训 |
|---|---|---|---|---|
| F1 | U 盘/cmd 反复搬运人力耗竭 | 早期方案依赖曼波人肉传命令 | SMB 推包+SSH 管道+脚本自诊断 | **能自动的绝不让人跑腿** |
| F2 | 「没有拦截,不要让我把输出给你」 | 让曼波贴报错的旧模式 | 日志自动回传 (install_log 等) | 信息流方向: 机器→我, 不是机器→人→我 |
| F3 | 修复引入新 bug ×2 (C3/C4) | 修复只测语法没测真实重启场景 | "重启后首跑必须实测"入规程 | 热修复的验证环境=出事故的那个环境 |
| F4 | 工位 A 模型不可用/限额 | 供应商波动 | 降级链 dev-worker→dev-worker-cn | 降级链实战有效 |
| F5 | 四机 md5 对拍才知版本漂移 | 各机副本代码落后主仓 | sync_vN.tgz 机制固化 | **改一处必分发四处+md5 对拍** |

## G. 统计

- 事故总数: 33 (环境 7 / 传输 3 / 代码 11 / 调度 9 / 口径 5 / 流程 5, 有交叉)
- 其中 ★我自己的修复/操作引入: 7 (C3/C4/E2/D3/D4 + C5 部分域 + 判重键遗留)
- 物理性(非 bug)问题: 2 (C10 分岔 / E1 口径代差)
- 数据永久损失: **0** (全部被判重+续跑+安全阀兜住)
- WSL VM 崩溃: 4 次, 全部 10min 内自愈
- 人力干预峰值: NUC2 SSH 接入 (~2h 手动), 其余均远程自动化
