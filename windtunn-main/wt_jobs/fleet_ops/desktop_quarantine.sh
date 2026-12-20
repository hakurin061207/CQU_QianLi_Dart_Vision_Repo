#!/bin/bash
# desktop_quarantine.sh — 桌面 WSL: 停产线 → 隔离 SURF6 带层毒配方的包目录 (2026-12-05)
# 背景: 桌面 WSL 仓库副本 /root/work/windtunnel 停在 11-19 (edcd1ca), 包定义 SURF_LEVEL=6 → addLayers true;
#       12-03~12-04 产的 P16 (13 例) 全带层, P06/P07 同副本所产一并隔离
bash /mnt/d/WindTunnelSuite/wt_jobs/tmp/stop_all.sh
Q=/root/sweep_pack_quarantine_surf6_1205
mkdir -p $Q
cd /root/sweep_pack_work || exit 9
for p in P06 P07 P16; do
  [ -d "$p" ] || { echo "$p: (absent)"; continue; }
  n=$(find $p -name results.json | wc -l); t=$(grep -c '^[0-9]' $p/table.csv 2>/dev/null)
  L=$(for c in $p/g_a*/case_*; do [ -f $c/system/snappyHexMeshDict ] && grep -hoE '^\s*addLayers\s+\w+' $c/system/snappyHexMeshDict; done | sort | uniq -c | tr -s ' \n' ' ;')
  echo "$p: results=$n rows=$t layers: $L"
  mv $p $Q/ && mv $p.outer.log $Q/ 2>/dev/null
done
echo "--- work root now:"; ls
echo "--- quarantine:"; ls $Q
