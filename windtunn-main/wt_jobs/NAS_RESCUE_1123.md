# NAS 数据归档与救援报告 (2026-11-23 23:20)

## 事故: 两台 NUC D 盘写满 → WSL E_FAIL 停机约 14h (08:35~22:13)

### 根因
- ext4.vhdx 增到 124.6/125.9 GB, D 盘 138GB 全满
- run_sweep 无清理: 每例 processor*/时间目录留存 (~3GB/例 × 55+ 例)

### 救援链 (全数据零损失)
1. vhdx 复制 D→C (两台各 4.1min, SHA256 校验)
2. 注册表 BasePath 改 C:\WSL → WSL 从 C 盘启动 (数据完整)
3. tar 救援包 (表+status+results+日志) → 台式机 → NAS
4. 旧 D 盘 vhdx 删除, D 盘释放

### NAS 归档 (vault/p01_master_1123/, 141 文件)
- desktop: P01s4/P06/P07 表+results (89 文件)
- qianli: P01s1/TA20/TA15 + LBM bf 20 锚点 + T1 老 4 行 (46 文件)
- nuc1: rescue tar (P02 55行 + P03 54行 + P10/P11/P16/P17)
- nuc2: rescue tar (P04 46行 + P05 38行 + P12)
- merged: **master_1123.csv 299 行 + verify_1123.json**

### 归并质量
- merge_master: 零重复键 ✅, 六表头一致 ✅
- verify 七道关: **PASS** (老表对拍 WARN 13 条 = 已知边界层口径代差)
- 分岔组打标: 7 组 (P02 α±5β±2.5 ×3, P03 α-5β±5 ×2 + α5β-5, P04 α5β5)
  双簇 CD 0.085~0.227, 跳变 127-151%

### 主表进度: 299/935 (32%)
### 队列状态: 四机全部恢复 (C 盘 WSL, root 835G/115G 可用)
