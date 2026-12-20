#!/bin/bash
# bench_all.sh — 单机并行效率基准序列: 先测各单槽 NP, 再测双槽并发 (NP x2 同时起, 稳态窗口重叠)
# 用法: bash bench_all.sh <PACK> <DUAL_NP> <singleNP...>     (SRC_CASE 自动取该包首个有网格的 case)
PACK=${1:?}; DUAL=${2:?}; shift 2
D=$(cd "$(dirname "$0")" && pwd)
ROOT="${WORK_ROOT:-$HOME/sweep_pack_work}"
SRC=""
for c in "$ROOT/$PACK"/g_a*/case_*; do
  [ -f "$c/constant/polyMesh/points" ] && [ -f "$c/0/U" ] && [ -f "$c/system/controlDict" ] && { SRC="$c"; break; }
done
[ -n "$SRC" ] || { echo "BENCH no src case under $ROOT/$PACK"; exit 2; }
echo "[$(date +%T)] host=$(hostname) cpus=$(nproc) src=$SRC"
for NP in "$@"; do bash "$D/bench_np.sh" "$SRC" "$NP" 50 s; done
echo "--- dual slot: NP=$DUAL x2 concurrent"
bash "$D/bench_np.sh" "$SRC" "$DUAL" 50 d1 &
P1=$!
bash "$D/bench_np.sh" "$SRC" "$DUAL" 50 d2 &
P2=$!
wait $P1 $P2
rm -rf "$HOME/bench"
echo "[$(date +%T)] BENCH-DONE $(hostname)"
