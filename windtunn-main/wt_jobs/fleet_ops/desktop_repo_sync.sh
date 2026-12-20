#!/bin/bash
# desktop_repo_sync.sh — 桌面 WSL 仓库副本对齐真源 (2026-12-05)
# 背景: /root/work/windtunnel 是 11-19 的旧副本 (edcd1ca, 包定义 SURF_LEVEL=6 带层毒配方), 从未同步 11-29 的修复;
#       12-03~12-04 桌面产的 P06/P07/P16 共 35 行全部带层 → 作废隔离。本脚本把旧副本挪开, 浅克隆 D:\WindTunnelSuite 替换。
set -e
df -h / | tail -1 | awk '{print "root fs: size="$2" used="$3" avail="$4}'
cd /root/work
[ -d windtunnel ] && mv windtunnel windtunnel.stale_1119_1205 && echo "old copy -> /root/work/windtunnel.stale_1119_1205"
git clone -q --depth 1 file:///mnt/d/WindTunnelSuite windtunnel
cd windtunnel
echo "clone HEAD : $(git log --oneline -1)"
echo "truth HEAD : $(git --git-dir=/mnt/d/WindTunnelSuite/.git log --oneline -1)"
S=openfoam/airframe-sweep
echo "clone_case md5: $(md5sum $S/clone_case.sh | cut -c1-12) (期望 7144ba5a38)"
echo "run_sweep_v2 md5: $(md5sum $S/run_sweep_v2.sh | cut -c1-12)"
python3 - <<'PY'
import json, glob
bad = []
for f in sorted(glob.glob('openfoam/airframe-sweep/sweep_packs/packs/*.json')):
    if 'T1' in f or '/TA' in f:
        continue
    d = json.load(open(f))
    if d['env']['SURF_LEVEL'] != 5:
        bad.append((f.split('/')[-1], d['env']['SURF_LEVEL']))
print('packs with SURF!=5 (non-T1/TA):', bad if bad else 'none')
d = json.load(open('openfoam/airframe-sweep/sweep_packs/packs/P15g3.json'))
print('P15g3:', d['pack_id'], d['group_range'], d['cases'], d['env'])
PY
echo "geom stl count: $(ls $S/cad/v1/cfd_geom_multi_parallel/*.stl | wc -l)"
