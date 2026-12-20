#!/usr/bin/env bash
# 舵效加急批 (T1q) 双道并行版 — 主会话 2026-11-15 批准 np=7x2
#   道 A: d1p d2p d3p d4p d13dd | 道 B: d1m d2m d3m d4m d24dd (两道位形不相交)
# SURF_LEVEL=6 FIN_LEVEL=8 BOX_LEVEL=3, addLayers=off (T0 同族无层口径, 主会话已接受),
# V20 alpha0 beta0, endTime=1500, 每例 np=<NP_PER_LANE> (默认 7)
#
# 历史要点:
#   - case_template addLayersControls 曾缺 featureAngle (T1 389 连败根因), 主会话 11-15 已修
#     模板; 本批仍走无层口径 (与 d0/T0 基线同族), 批尾重启的 T1 将用修好的模板带层跑.
#   - 2026-11-15 v2: 双道并行 + 网格复用 (constant/polyMesh 在且 CASEINFO 对应位形则跳过
#     make_case+mesh) + 表追加 flock 串行化.
#
# 用法: setsid nohup ./delta_sweep_t1q.sh <root> [np_per_lane] >> <root>/delta.log 2>&1 < /dev/null &
# 断点: 表已有 ^tag, 行 → 跳过; results.json 在但行缺 → 只补 delta_post; 网格在 → 复用
set -euo pipefail

ROOT=${1:-$HOME/sweep_delta}
NP=${2:-7}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT_CSV=$ROOT/delta_table_t1q.csv
GEOM_BASE=${GEOM_BASE:-$HOME/fluidx3d_v3/FluidX3D-master/bin/delta_geom}
CASES_CSV=$GEOM_BASE/delta_cases.csv
V=20; ALPHA=0; BETA=0; ENDT=600   # |a|=0 家规档 (run_sweep_v2 分档 <=5°→600; 主会话 11-15 裁决, 卡面 1500 为笔误)
SURF_LEVEL=6; FIN_LEVEL=8; BOX_LEVEL=3   # 只以 env 前缀传给 make_case, 不 export (防 run_solve 误改 endTime)
LANE_A=${LANE_A:-"d1p d2p d3p d4p d13dd"}
LANE_B=${LANE_B:-"d1m d2m d3m d4m d24dd"}
# 松弛因子 (v4): 模板 p0.9/U0.9/kw0.85 对部分舵偏位形早期瞬态发散 (11-15 四例 sigFpe@64-133步).
# 稳态求解收敛解与松弛无关, 降档只改收敛路径 — 答案保持. 默认=模板值 (对已收敛例无扰动).
RELAX_P=${RELAX_P:-0.9}
RELAX_U=${RELAX_U:-0.9}
RELAX_KW=${RELAX_KW:-0.85}

mkdir -p "$ROOT"
exec 9>"$ROOT/.delta_lock"
flock -n 9 || { echo "delta 批已在跑 (锁 $ROOT/.delta_lock 被占)"; exit 1; }

# OpenFOAM 环境自适应 (照抄 run_solve.sh 三路探测; 本机实测 ~/OpenFOAM-12)
set +e; set +u
if [ -f /opt/openfoam12/etc/bashrc ]; then FOAM_ENV=/opt/openfoam12/etc/bashrc
elif [ -f "$HOME/OpenFOAM-12/etc/bashrc" ]; then FOAM_ENV="$HOME/OpenFOAM-12/etc/bashrc"
elif [ -f /usr/lib/openfoam/openfoam12/etc/bashrc ]; then FOAM_ENV=/usr/lib/openfoam/openfoam12/etc/bashrc
else FOAM_ENV=""; fi
[ -n "$FOAM_ENV" ] || { echo "找不到 OpenFOAM v12 bashrc"; exit 1; }
source "$FOAM_ENV" 2>/dev/null
command -v blockMesh >/dev/null 2>&1 || { echo "source $FOAM_ENV 后仍无 blockMesh — 拒绝发车"; exit 1; }
set -eu

secs() { date +%s; }
mem_now() { LC_ALL=C free -m | awk '/^Mem:/{printf "%dM used / %dM", $3, $2}'; }

# 单道流水: $1=道号(A/B) $2=tag 列表
run_lane() {
  local LN=$1; shift
  local TAGS="$*"
  local T_LANE0=$(secs) n=0 tot=0 t
  for t in $TAGS; do tot=$((tot+1)); done
  log() { echo "[$(date '+%m-%d %H:%M:%S')][$LN] $*"; }

  for TAG in $TAGS; do
    local CASE=$ROOT/case_delta_$TAG

    # 断点 1: 表里已有该 tag 行 → 完工
    if [ -f "$OUT_CSV" ] && grep -q "^$TAG," "$OUT_CSV"; then
      log "[$TAG] 表中已有, 跳过"; n=$((n+1)); continue
    fi
    # 断点 2: results.json 在 → 只补后处理行 (flock 串行护表)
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
      # 治理纪律: 残 case 无 results → rm 重建
      if [ -d "$CASE" ]; then log "[$TAG] 残 case 无 results, rm 重建"; rm -rf "$CASE"; fi
      log "[$TAG] ($((n+1))/$tot) make_case S$SURF_LEVEL/F$FIN_LEVEL/B$BOX_LEVEL geom=$GEOM_BASE/$TAG"
      SURF_LEVEL=$SURF_LEVEL FIN_LEVEL=$FIN_LEVEL BOX_LEVEL=$BOX_LEVEL \
        GEOM_DIR="$GEOM_BASE/$TAG" "$HERE/make_case.sh" "$V" "$ALPHA" "$BETA" "$CASE" \
        > "$ROOT/mk.$TAG.log" 2>&1
      # 分层补丁: addLayers true → false (口径: T0 同族无层; 见文件头)
      sed -i 's/^\(addLayers[[:space:]]*\)true;/\1false;/' "$CASE/system/snappyHexMeshDict"
      log "[$TAG] meshing (blockMesh+snappy, addLayers off)..."
      if ( cd "$CASE" && blockMesh > log.blockMesh 2>&1 \
          && snappyHexMesh -overwrite > log.snappy 2>&1 ); then
        log "[$TAG] mesh ok ($(( $(secs)-TC ))s)"
      else
        log "[$TAG] MESH FAILED — $CASE/log.snappy"; continue
      fi
    fi

    # 松弛档应用 (v4, 网格块后=新建 case 也有 fvSolution): 默认=模板原值即无操作语义;
    # 失败例重跑用 RELAX_P/U/KW 降档 — 稳态收敛解与松弛无关, 只改收敛路径
    sed -i "s/^\(        p[[:space:]]*\)0\.[0-9]*;/\1$RELAX_P;/" "$CASE/system/fvSolution"
    sed -i "s/^\(        U[[:space:]]*\)0\.[0-9]*;/\1$RELAX_U;/" "$CASE/system/fvSolution"
    sed -i "s/^\(        \"(k|omega)\"[[:space:]]*\)0\.[0-9]*;/\1$RELAX_KW;/" "$CASE/system/fvSolution"
    log "[$TAG] 松弛档: p=$RELAX_P U=$RELAX_U k|omega=$RELAX_KW"

    log "[$TAG] solve np=$NP endTime=$ENDT (不带 SURF_LEVEL env, 防 endTime 被强改 3000) | mem: $(mem_now)"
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
echo "[$(date '+%m-%d %H:%M:%S')] ===== 舵效加急批 v2 双道启动 root=$ROOT np/lane=$NP | S6/F8/B3 addLayers=off | V$V a$ALPHA b$BETA ET=$ENDT"
echo "[$(date '+%m-%d %H:%M:%S')] 道A: $LANE_A"
echo "[$(date '+%m-%d %H:%M:%S')] 道B: $LANE_B"

run_lane A $LANE_A & PA=$!
run_lane B $LANE_B & PB=$!
set +e
wait $PA; RA=$?
wait $PB; RB=$?
set -eu

# 行数口径统计 (表为唯一真源)
n_tot=0; n_done=0
for t in $LANE_A $LANE_B; do
  n_tot=$((n_tot+1))
  if [ -f "$OUT_CSV" ] && grep -q "^$t," "$OUT_CSV"; then n_done=$((n_done+1)); fi
done
echo "[$(date '+%m-%d %H:%M:%S')] ===== 舵效加急批 v2 结束: $n_done/$n_tot (laneA=$RA laneB=$RB, $(( ($(secs)-T_ALL0)/60 ))min) → $OUT_CSV"
[ "$n_done" -lt "$n_tot" ] && echo "[$(date '+%m-%d %H:%M:%S')] WARN: 缺 $((n_tot-n_done)) 行 — 重跑本脚本可断点补"

# ---- 批尾: 原样重启 T1 runner (任务卡指令, 逐字同义; 模板已由主会话修复) ----
if pgrep -f "run_sweep_v[2]" >/dev/null 2>&1; then
  echo "[$(date '+%m-%d %H:%M:%S')] T1 重启跳过: 已有 run_sweep_v2 在跑"
else
  echo "[$(date '+%m-%d %H:%M:%S')] 舵效批结束 — 重启 T1 runner (SURF6/FIN8, 模板已修 featureAngle)"
  cd "$HERE"
  OUT_CSV=$HOME/sweep_t1/t1_table.csv \
  SWEEP_V="20 21 22 23 24 25" \
  SWEEP_ALPHA="-15 -12.5 -10 -7.5 -5 -2.5 0 2.5 5 7.5 10 12.5 15" \
  SWEEP_BETA="-15 -10 -5 0 5 10 15" \
  SURF_LEVEL=6 FIN_LEVEL=8 BOX_LEVEL=3 \
  GEOM_DIR="$HERE/cad/v1/cfd_geom_multi_parallel" \
  setsid nohup ./run_sweep_v2.sh "$HOME/sweep_t1" 14 >> "$HOME/sweep_t1/sweep.log" 2>&1 < /dev/null &
  echo "[$(date '+%m-%d %H:%M:%S')] T1 runner 重启 pid=$!"
fi
