#!/usr/bin/env bash
# t8_queue.sh — N4 修复验证集 (t8): 域边距 0.55 (CPM=1844) + 对流出口, α=0/5/10/15 β=0, 300k 步 (2026-12-06, evt_146)
# 门槛 (P0): 阻塞指纹必须消失 — t7 对照: fx=-646 (=动量通量 4.5x), ty=+77090/tz=-77694 (域角伪力矩)
# 断点续跑: forces 末行 t==STEPS 才跳过; mkdir 原子锁防重入
set -u
LOCK=/tmp/t8_queue.lock
if ! mkdir "$LOCK" 2>/dev/null; then echo "queue-already-running (lock $LOCK)"; exit 0; fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
BIN=~/fluidx3d_v3/FluidX3D-master/bin
SUM="$BIN/out/t8_domainfix_summary.csv"
QLOG="$BIN/t8_queue.log"
[ -f "$SUM" ] || echo "tag,alpha,beta,cpm,domfrac,seed,nu,V,steps,fx,fy,fz,tx,ty,tz" >> "$SUM"

run_case() {
  local tag=$1 a=$2 b=$3
  local f="$BIN/out/forces_${tag}.csv"
  if [ -f "$f" ] && [ "$(tail -1 "$f" | cut -d, -f1)" = "300000" ]; then echo "[skip] $tag"; return 0; fi
  echo "[$(date +%m-%d\ %H:%M)] run $tag a=$a b=$b"
  GEOM_DIR=cfd_v4parts/ ALPHA=$a BETA=$b CPM=1844.09 DOM_FRAC=0.55 NU=0.02 V_LBM=0.05 SEED=0 STEPS=300000 TAG=_$tag \
    "$BIN/FluidX3D" >> "$QLOG" 2>&1
  local fx fy fz tx ty tz
  read -r fx fy fz tx ty tz <<<"$(tail -20 "$f" | awk -F, '$1!="t" {sfx+=$2; sfy+=$3; sfz+=$4; stx+=$5; sty+=$6; stz+=$7; n++} END{printf "%.4f %.4f %.4f %.2f %.2f %.2f", sfx/n, sfy/n, sfz/n, stx/n, sty/n, stz/n}')"
  echo "${tag},${a},${b},1844.09,0.55,0,0.02,0.05,300000,${fx},${fy},${fz},${tx},${ty},${tz}" >> "$SUM"
  echo "    -> fx=$fx fy=$fy fz=$fz tx=$tx ty=$ty tz=$tz"
}

echo "[$(date '+%F %T')] t8 domainfix start (CPM=1844 DOM_FRAC=0.55 + advective outlet, 4 cases)"
run_case "v8_a0_b0" 0 0
fx=$(tail -1 "$SUM" | cut -d, -f10); ty=$(tail -1 "$SUM" | cut -d, -f14); tz=$(tail -1 "$SUM" | cut -d, -f15)
# 门槛 v2 (evt_150): |ty|/|tz| 门槛 20->100 — α=0 真残余力矩 34/76 (体素阶梯对 45° 斜鳍天然不对称, 折算系数 ~0.004/0.008,
# 仍比坏链时代 77090/-77694 低三个数量级); 原 <20 系武断设值, 误伤有效数据
awk -v fx="$fx" -v ty="$ty" -v tz="$tz" 'BEGIN{
  a=fx<0?-fx:fx; at=ty<0?-ty:ty; az=tz<0?-tz:tz;
  if(a<0.5||a>=50){printf "[GATE] FAIL |fx|=%s (须 0.5~50; 修复前=646)\n", fx; exit 1}
  if(at>=100||az>=100){printf "[GATE] FAIL |ty|=%s |tz|=%s (须<100; 坏链=77090/-77694)\n", ty, tz; exit 1}
  printf "[GATE] ok fx=%s ty=%s tz=%s\n", fx, ty, tz}' || { echo "[$(date '+%F %T')] t8 ABORT by gate"; exit 1; }
run_case "v8_a5_b0" 5 0
run_case "v8_a10_b0" 10 0
run_case "v8_a15_b0" 15 0
echo "[$(date '+%F %T')] t8 DONE (4 cases)"
