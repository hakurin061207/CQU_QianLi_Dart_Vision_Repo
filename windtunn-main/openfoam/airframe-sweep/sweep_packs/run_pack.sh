#!/usr/bin/env bash
# 领包执行器 — 一台机器领一个任务包, 输出独立表 + 状态回报
#   usage: run_pack.sh <PACK_ID> [WORK_ROOT]
#   产出: WORK_ROOT/<PACK_ID>/table.csv (合并用 collect.sh)
#         WORK_ROOT/<PACK_ID>/status.json (看板)
#   纪律: env 三件套自检不过不发车 (11-17 裸环境事故);
#         shell 不用 eval/嵌套 heredoc 解析参数 (多层引号会咬; 2026-11-18 实测 —
#         python 侧 argv 直传, 对包 JSON 键路径求值)
set +u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SWEEP_DIR=$(cd "$HERE/.." && pwd)

PACK=${1:?usage: run_pack.sh <PACK_ID> [WORK_ROOT]}
WORK_ROOT=${2:-$HOME/sweep_pack_work}
PACK_JSON="$HERE/packs/$PACK.json"
[ -f "$PACK_JSON" ] || { echo "FATAL: 无包定义 $PACK_JSON"; exit 1; }

# --- OpenFOAM env (显式 source) ---
for rc in "${FOAM_BASHRC:-}" /opt/openfoam12/etc/bashrc "$HOME/OpenFOAM-12/etc/bashrc" \
          /usr/lib/openfoam/openfoam12/etc/bashrc; do
  if [ -n "$rc" ] && [ -f "$rc" ]; then source "$rc" 2>/dev/null; EOF_RC="$rc"; break; fi
done
set -e
unset DISPLAY; export HWLOC_COMPONENTS=-gl

# --- 磁盘余量守卫 (2026-11-23 D 盘写满事故: vhdx 124G 涨满 138G 盘) ---
# WSL root 盘 <20G 拒发车 (场数据每例 ~3G; WORK_ROOT 与 root 同盘时一并覆盖)
DF_MIN_GB=20
avail_root=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
avail_work=$(df -BG --output=avail "${2:-$HOME/sweep_pack_work}" 2>/dev/null | tail -1 | tr -dc '0-9')
[ -z "$avail_work" ] && avail_work=$avail_root
avail_min=$(( avail_root < avail_work ? avail_root : avail_work ))
if [ "$avail_min" -lt "$DF_MIN_GB" ]; then
  echo "FATAL: 磁盘余量不足 (root=${avail_root}G, work=${avail_work}G, 阈值=${DF_MIN_GB}G) — 拒发车, 先清理 processor* 或压缩 vhdx"
  exit 3
fi

for t in blockMesh snappyHexMesh foamRun; do
  command -v "$t" >/dev/null || { echo "FATAL: $t 不在 PATH (bashrc=${EOF_RC:-none})"; exit 1; }
done

# --- 读包参数 (逐项 python -c + argv 直传; shell 层无 eval, python 侧对键路径求值) ---
pyget() { python3 -c "import json,sys;p=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$PACK_JSON" "$1"; }
PACK_ID=$(pyget 'p["pack_id"]')
SWEEP_V=$(pyget '" ".join(str(v) for v in p["V"])')
SURF_LEVEL=$(pyget 'p["env"]["SURF_LEVEL"]')
FIN_LEVEL=$(pyget 'p["env"]["FIN_LEVEL"]')
BOX_LEVEL=$(pyget 'p["env"]["BOX_LEVEL"]')
NP=$(pyget 'p["env"]["NP"]')
# 按机器覆盖 (2026-11-19 曼波: 除本机外利用率拉满; 内存实测 foamRun ~190MB/rank, 内存非瓶颈)
#   PACK_NP=10 bash run_pack.sh P02 → 用 10 rank, 不改包定义/不动 git
[ -n "${PACK_NP:-}" ] && NP="$PACK_NP"
CASES=$(pyget 'p["cases"]')
GROUPS_N=$(pyget 'len(p["groups"])')

ROOT="$WORK_ROOT/$PACK_ID"
mkdir -p "$ROOT"
OUT_CSV="$ROOT/table.csv"
export GEOM_DIR="$SWEEP_DIR/cad/v1/cfd_geom_multi_parallel"

echo "=== PACK $PACK_ID 领包 $(date '+%F %T') ==="
echo "groups=$GROUPS_N cases=$CASES V=$SWEEP_V"
echo "SURF=$SURF_LEVEL FIN=$FIN_LEVEL BOX=$BOX_LEVEL NP=$NP"
echo "root=$ROOT  blockMesh=$(command -v blockMesh)"

cat > "$ROOT/status.json" <<JSON
{"pack_id":"$PACK_ID","status":"running","host":"$(hostname)","pid":$$,
 "started":"$(date +%FT%T%z)","groups":$GROUPS_N,"cases":$CASES,"rows":0}
JSON

cd "$SWEEP_DIR" || exit 1
# 逐组跑 (包内 (α,β) 是任意配对, 不能靠 α×β 笛卡尔积; 单组 = 全 V, 保网格复用+热启动)
# process substitution (非管道): while 在当前 shell, PACK_FAIL 可回传 (管道子 shell 丢变量, 2026-11-19 07:00 修)
PACK_FAIL=0
# 组行列表先落盘再循环 (三重防 stdin 吞行: 循环体里 run_sweep_v2/notify 等子进程
# 会继承并消费 while 的 stdin, 只剩第 1 组 — 2026-11-20 04:5x 实测 P02/P03 各只跑 1 组)
GROUP_LIST=$(mktemp)
python3 -c "
import json,sys
for g in json.load(open(sys.argv[1]))['groups']:
    print('%s %s' % (g['alpha'], g['beta']))" "$PACK_JSON" > "$GROUP_LIST"
while read -r A B; do
  echo "----- [$(date +%H:%M:%S)] group alpha=$A beta=$B -----"
  if OUT_CSV="$OUT_CSV" SWEEP_V="$SWEEP_V" SWEEP_ALPHA="$A" SWEEP_BETA="$B" \
  SURF_LEVEL=$SURF_LEVEL FIN_LEVEL=$FIN_LEVEL BOX_LEVEL=$BOX_LEVEL \
  GEOM_DIR="$GEOM_DIR" \
    ./run_sweep_v2.sh "$ROOT/g_a${A}_b${B}" "$NP" >> "$ROOT/pack.log" 2>&1 </dev/null; then
    :
  else
    echo "  group alpha=$A beta=$B 有失败例 (继续下一组)"
    PACK_FAIL=$((PACK_FAIL+1))
  fi
  # 组完成 → 清该组场数据 (磁盘防护 2026-11-24; results/table 已持久化, 热启动链组内已完成使命)
  find "$ROOT/g_a${A}_b${B}" -mindepth 2 -name "processor*" -type d -exec rm -rf {} + 2>/dev/null
  find "$ROOT/g_a${A}_b${B}" -mindepth 2 -type d -regextype posix-extended -regex ".*/case_[^/]+/[1-9][0-9]*(\.[0-9]+)?" -exec rm -rf {} + 2>/dev/null
done < "$GROUP_LIST"
rm -f "$GROUP_LIST"

# 每包收尾: table+status+results 实时推 NAS (数据住在 NAS 铁律; 静默失败不影响产线)
if [ -n "${NAS_PUSH:-}" ] && [ -f /root/.nas_push_enabled ]; then
  NAS_HOST=qianli@192.168.31.153
  ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=10 -p 2222 $NAS_HOST \
    "mkdir -p /mnt/nas_data/公用/windtunnel-vault/p01_master_1123/$(hostname)" 2>/dev/null
  rsync -a -e "ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=10 -p 2222" \
    --include="*/" --include="table.csv" --include="status.json" --include="results.json" --exclude="*" \
    "$ROOT/" "$NAS_HOST:$V/$(hostname)/" 2>/dev/null && echo "  [nas] pushed $PACK_ID"
fi

ROWS=$(python3 -c "
import sys,os
p=sys.argv[1]
n=0
if os.path.exists(p):
    for l in open(p,encoding='utf-8',errors='replace'):
        if l.strip() and not l.startswith('#') and not l.startswith('V,'):
            n+=1
print(n)" "$OUT_CSV")
# 状态诚实化 (A1, 2026-11-19 审查): rows<cases 或组有失败 → partial, 禁写 done
if [ "$ROWS" -ge "$CASES" ] && [ "$PACK_FAIL" -eq 0 ]; then
  ST="done"
elif [ "$ROWS" -gt 0 ] || [ "$PACK_FAIL" -gt 0 ]; then
  ST="partial"
else
  ST="failed"
fi
cat > "$ROOT/status.json" <<JSON
{"pack_id":"$PACK_ID","status":"$ST","host":"$(hostname)",
 "finished":"$(date +%FT%T%z)","groups":$GROUPS_N,"cases":$CASES,"rows":$ROWS,"group_fail":$PACK_FAIL}
JSON
echo "PACK $PACK_ID $ST rows=$ROWS/$CASES group_fail=$PACK_FAIL"
# 完包级弹窗 (11-24 降噪方案: 组级通知已静默, 只有整包收官弹这一个 — 每天 ≤17 个)
case "$ST" in
  done)     "$HERE/notify_done.sh" "[重要] 包完成 $PACK_ID" "$ROWS/$CASES 例全绿, 机器 $(hostname)" ;;
  partial)  "$HERE/notify_done.sh" "[重要] 包部分完成 $PACK_ID" "$ROWS/$CASES 例 (有失败组 $PACK_FAIL 个), 需检查" ;;
  failed)   "$HERE/notify_done.sh" "[重要] 包失败 $PACK_ID" "$ROWS/$CASES 例, 排查后重发" ;;
esac
