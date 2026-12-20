#!/usr/bin/env bash
# ============================================================
#  delta_sweep_v5.sh — 舵效层1 重算 (2026-12-07, evt_154 后曼波"都推进")
#  与 delta_sweep_t1q.sh (delta_t1q_recovered/) 的差异:
#   ①口径改主线: SURF_LEVEL=5 FIN_LEVEL=7 BOX_LEVEL=3 (与 935 主表同族; 旧批 S6/F8 作废 evt_151/153)
#   ②批尾 T1-runner 自动重启 **摘除** (旧脚本会连带拉起旧口径扫气线, evt_146 障碍清单第 4 条)
#   ③新根目录 sweep_delta_v5 (与作废旧数据 sweep_delta 隔离)
#   ④d0 基线 = master_final.csv V20 a0 b0 行 (CD=0.1439, 与增量同族; delta_lookup 查表差分即得)
#  其余机制 (双道/网格复用/断点/flock/松弛档) 沿用已验证实现
#  用法: setsid nohup bash delta_sweep_v5.sh <root> [np_per_lane] >> <log> 2>&1 < /dev/null &
# ============================================================
set -euo pipefail

ROOT=${1:-$HOME/sweep_delta_v5}
NP=${2:-7}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT_CSV=$ROOT/delta_table_v5.csv
GEOM_BASE=${GEOM_BASE:-$HOME/fluidx3d_v3/FluidX3D-master/bin/delta_geom}
CASES_CSV=$GEOM_BASE/delta_cases.csv
V=20; ALPHA=0; BETA=0; ENDT=600   # |a|=0 家规档 (与主线 ET 分档一致)
SURF_LEVEL=5; FIN_LEVEL=7; BOX_LEVEL=3   # 主线口径 (935 主表同族; 只以 env 前缀传给 make_case)
LANE_A=${LANE_A:-"d1p d2p d3p d4p d13dd"}
LANE_B=${LANE_B:-"d1m d2m d3m d4m d24dd"}
RELAX_P=${RELAX_P:-0.9}
RELAX_U=${RELAX_U:-0.9}
RELAX_KW=${RELAX_KW:-0.85}

mkdir -p "$ROOT"
exec 9>"$ROOT/.delta_lock"
flock -n 9 || { echo "delta 批已在跑 (锁 $ROOT/.delta_lock 被占)"; exit 1; }

# OpenFOAM 环境自适应 (照抄 run_solve.sh 三路探测)
set +e; set +u
if [ -f /opt/openfoam12/etc/bashrc ]; then FOAM_ENV=/opt/openfoam12/etc/bashrc
elif [ -f "$HOME/OpenFOAM-12/etc/bashrc" ]; then FOAM_ENV="$HOME/OpenFOAM-12/etc/bashrc"
elif [ -f /usr/lib/openfoam/openfoam12/etc/bashrc ]; then FOAM_ENV="/usr/lib/openfoam/openfoam12/etc/bashrc"
else FOAM_ENV=""; fi
[ -n "$FOAM_ENV" ] || { echo "找不到 OpenFOAM v12 bashrc"; exit 1; }
source "$FOAM_ENV" 2>/dev/null
command -v blockMesh >/dev/null 2>&1 || { echo "source $FOAM_ENV 后仍无 blockMesh — 拒绝发车"; exit 1; }
set -eu

secs() { date +%s; }
mem_now() { LC_ALL=C free -m | awk '/^Mem:/{printf "%dM used / %dM", $3, $2}'; }

run_lane() {
  local LN=$1; shift
  local TAGS="$*"
  local T_LANE0=$(secs) n=0 tot=0 t
  for t in $TAGS; do tot=$((tot+1)); done
  log() { echo "[$(date '+%m-%d %H:%M:%S')][$LN] $*"; }

  for TAG in $TAGS; do
    local CASE=$ROOT/case_delta_$TAG

    if [ -f "$OUT_CSV" ] && grep -q "^$TAG," "$OUT_CSV"; then
      log "[$TAG] 表中已有, 跳过"; n=$((n+1)); continue
    fi
    if [ -f "$CASE/results.json" ]; then
      log "[$TAG] results.json 在, 只补 delta_post"
      if flock "$ROOT/.csv_lock" python3 "$HERE/delta_post.py" "$CASE" "$TAG" \
           --cases-csv "$CASES_CSV" --out "$OUT_CSV" \
           --mass-props "$HERE/cad/v1/cfd/mass_properties.json" >> "$ROOT/delta_post.log" 2>&1; then
        log "[$TAG] 补行完成: $(grep "^$TAG," "$OUT_CSV")"; n=$((n+1))
      else
        log "[$TAG] 补行 FAILED — 查 $ROOT/delta_post.log"
      fi
      continue
    fi

    local TC=$(secs)
    local MESHED=0
    if [ -d "$CASE/constant/polyMesh" ] && [ -f "$CASE/CASEINFO" ] \
       && grep -q "geom_dir=.*delta_geom/$TAG\$" "$CASE/CASEINFO"; then
      log "[$TAG] ($((n+1))/$tot) 复用已有网格 $CASE"
      MESHED=1
    fi
    if [ "$MESHED" -eq 0 ]; then
      if [ -d "$CASE" ]; then log "[$TAG] 残 case 无 results, rm 重建"; rm -rf "$CASE"; fi
      log "[$TAG] ($((n+1))/$tot) make_case S$SURF_LEVEL/F$FIN_LEVEL/B$BOX_LEVEL geom=$GEOM_BASE/$TAG"
      SURF_LEVEL=$SURF_LEVEL FIN_LEVEL=$FIN_LEVEL BOX_LEVEL=$BOX_LEVEL \
        GEOM_DIR="$GEOM_BASE/$TAG" "$HERE/make_case.sh" "$V" "$ALPHA" "$BETA" "$CASE" \
        > "$ROOT/mk.$TAG.log" 2>&1
      # 无层口径 (主线 SURF5 同族; make_case 模板在 S5 下应已 false, 此行保底)
      sed -i 's/^\(addLayers[[:space:]]*\)true;/\1false;/' "$CASE/system/snappyHexMeshDict"
      log "[$TAG] meshing (blockMesh+snappy, addLayers off)..."
      if ( cd "$CASE" && blockMesh > log.blockMesh 2>&1 \
          && snappyHexMesh -overwrite > log.snappy 2>&1 ); then
        log "[$TAG] mesh ok ($(( $(secs)-TC ))s)"
      else
        log "[$TAG] MESH FAILED — $CASE/log.snappy"; continue
      fi
    fi

    sed -i "s/^\(        p[[:space:]]*\)0\.[0-9]*;/\1$RELAX_P;/" "$CASE/system/fvSolution"
    sed -i "s/^\(        U[[:space:]]*\)0\.[0-9]*;/\1$RELAX_U;/" "$CASE/system/fvSolution"
    sed -i "s/^\(        \"(k|omega)\"[[:space:]]*\)0\.[0-9]*;/\1$RELAX_KW;/" "$CASE/system/fvSolution"
    log "[$TAG] 松弛档: p=$RELAX_P U=$RELAX_U k|omega=$RELAX_KW"

    log "[$TAG] solve np=$NP endTime=$ENDT | mem: $(mem_now)"
    if ( unset SURF_LEVEL; "$HERE/run_solve.sh" "$CASE" "$NP" "$ENDT" ) \
        > "$ROOT/solve.$TAG.log" 2>&1; then
      log "[$TAG] solved ($(( $(secs)-TC ))s$( [ $MESHED -eq 1 ] && echo ', 网格复用' ))"
    else
      log "[$TAG] SOLVE FAILED — $ROOT/solve.$TAG.log"; continue
    fi

    log "[$TAG] post_process + delta row..."
    if flock "$ROOT/.csv_lock" python3 "$HERE/delta_post.py" "$CASE" "$TAG" \
         --cases-csv "$CASES_CSV" --out "$OUT_CSV" \
         --mass-props "$HERE/cad/v1/cfd/mass_properties.json" >> "$ROOT/delta_post.log" 2>&1; then
      n=$((n+1))
      log "[$TAG] ROW: $(grep "^$TAG," "$OUT_CSV")"
    else
      log "[$TAG] POST FAILED — $ROOT/delta_post.log (results.json 已留, 重跑本脚本可只补行)"
      continue
    fi

    local EL=$(( $(secs)-T_LANE0 ))
    log "[$TAG] 道进度 $n/$tot | 道内已用 $((EL/60))min | mem: $(mem_now)"
  done
  log "道结束: $n/$tot"
}

T_ALL0=$(secs)
echo "[$(date '+%m-%d %H:%M:%S')] ===== 舵效层1 重算 v5 启动 root=$ROOT np/lane=$NP | S5/F7/B3 主线口径 | V$V a$ALPHA b$BETA ET=$ENDT"
echo "[$(date '+%m-%d %H:%M:%S')] 道A: $LANE_A"
echo "[$(date '+%m-%d %H:%M:%S')] 道B: $LANE_B"

run_lane A $LANE_A & PA=$!
run_lane B $LANE_B & PB=$!
set +e
wait $PA; RA=$?
wait $PB; RB=$?
set -eu

n_tot=0; n_done=0
for t in $LANE_A $LANE_B; do
  n_tot=$((n_tot+1))
  if [ -f "$OUT_CSV" ] && grep -q "^$t," "$OUT_CSV"; then n_done=$((n_done+1)); fi
done
echo "[$(date '+%m-%d %H:%M:%S')] ===== 舵效层1 重算 v5 结束: $n_done/$n_tot (laneA=$RA laneB=$RB, $(( ($(secs)-T_ALL0)/60 ))min) → $OUT_CSV"
[ "$n_done" -lt "$n_tot" ] && echo "[$(date '+%m-%d %H:%M:%S')] WARN: 缺 $((n_tot-n_done)) 行 — 重跑本脚本可断点补"
# (v5: 批尾 T1-runner 自动重启已摘除 — evt_146 障碍清单; 旧口径扫描线永不复活)
