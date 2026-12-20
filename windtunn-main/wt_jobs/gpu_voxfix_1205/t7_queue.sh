#!/usr/bin/env bash
# t7_queue.sh — LBM 最小验证集: 修复后几何 (vox_union, 2026-12-05) × nx440 × α=0/5/10/15 β=0 (2026-12-05, 验收第四轮)
# 目的: 12-05 前全部 LBM 批次都是残缺几何 (evt_137), 这是第一组在完整镖体上的 LBM 力, 供与 RANS 同点对比、裁决 LBM 线去留
# 口径: 同 t5/t6 — NX 翻倍 nu 翻倍 (nx440 nu=0.02), V=0.05, seed 0, 300k 步, 末 20 行时均 (与 st/t4 锚同窗口)
# 已知局限 (对比时必须记着): N4 域缺陷未修 (镖体首尾顶到进出口边界); LBM 为低 Re 层流解 (Re_lattice≈1.1e3), 与 RANS 湍流不同源
# 断点续跑: forces 末行 t==STEPS 才跳过; mkdir 原子锁防重入; 新 TAG (v7_*) 不覆盖旧批
set -u
LOCK=/tmp/t7_queue.lock
if ! mkdir "$LOCK" 2>/dev/null; then echo "queue-already-running (lock $LOCK)"; exit 0; fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
BIN=~/fluidx3d_v3/FluidX3D-master/bin
SUM="$BIN/out/t7_minival_summary.csv"
QLOG="$BIN/t7_queue.log"
[ -f "$SUM" ] || echo "tag,alpha,beta,nx,seed,nu,V,steps,fx,fy,fz,tx,ty,tz" >> "$SUM"

run_case() {
  local tag=$1 a=$2 b=$3 nx=$4 nu=$5 v=$6 seed=$7 steps=$8
  local f="$BIN/out/forces_${tag}.csv"
  if [ -f "$f" ] && [ "$(tail -1 "$f" | cut -d, -f1)" = "$steps" ]; then echo "[skip] $tag"; return 0; fi
  echo "[$(date +%m-%d\ %H:%M)] run $tag a=$a b=$b nx=$nx nu=$nu"
  GEOM_DIR=cfd_v4parts/ ALPHA=$a BETA=$b NX=$nx NU=$nu V_LBM=$v SEED=$seed STEPS=$steps TAG=_$tag \
    "$BIN/FluidX3D" >> "$QLOG" 2>&1
  local fx fy fz tx ty tz
  read -r fx fy fz tx ty tz <<<"$(tail -20 "$f" | awk -F, '$1!="t" {sfx+=$2; sfy+=$3; sfz+=$4; stx+=$5; sty+=$6; stz+=$7; n++} END{printf "%.4f %.4f %.4f %.2f %.2f %.2f", sfx/n, sfy/n, sfz/n, stx/n, sty/n, stz/n}')"
  echo "${tag},${a},${b},${nx},${seed},${nu},${v},${steps},${fx},${fy},${fz},${tx},${ty},${tz}" >> "$SUM"
  echo "    -> fx=$fx fy=$fy fz=$fz tx=$tx ty=$ty tz=$tz"
}

echo "[$(date '+%F %T')] t7 minival start (fixed geometry vox_union, 4 cases)"
# 几何自检: 修复版二进制 + 并集模式 (无 VOX_LEGACY) — 首例日志须出现 97259 量级格数 (若带 VOX_DEBUG)
run_case "v7_a0_b0"   0  0 440 0.02 0.05 0 300000
fx=$(tail -1 "$SUM" | cut -d, -f9)
awk -v fx="$fx" 'BEGIN{a=fx<0?-fx:fx; if(a<100||a>=1000){printf "[GATE] FAIL fx=%s\n", fx; exit 1} printf "[GATE] ok fx=%s\n", fx}' || { echo "[$(date '+%F %T')] t7 ABORT by P0 gate"; exit 1; }
run_case "v7_a5_b0"   5  0 440 0.02 0.05 0 300000
run_case "v7_a10_b0" 10  0 440 0.02 0.05 0 300000
run_case "v7_a15_b0" 15  0 440 0.02 0.05 0 300000
echo "[$(date '+%F %T')] t7 DONE (4 cases)"
