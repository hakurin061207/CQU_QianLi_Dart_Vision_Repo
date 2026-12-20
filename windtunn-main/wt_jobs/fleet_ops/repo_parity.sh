#!/bin/bash
# repo_parity.sh — 仓库副本一致性核查 (2026-12-05 桌面副本漂移事故后新增): 关键脚本 md5 + 包定义 SURF 档 + git HEAD + 几何指纹
# 用法: bash repo_parity.sh      (qianli: ~/windtunnel  NUC/桌面 WSL: /root/work/windtunnel)
SP=""
for d in /root/work/windtunnel/openfoam/airframe-sweep/sweep_packs "$HOME/windtunnel/openfoam/airframe-sweep/sweep_packs"; do
  [ -f "$d/pack_queue.sh" ] && SP="$d" && break
done
[ -n "$SP" ] || { echo "SP-FAIL: 找不到 sweep_packs"; exit 9; }
A=$(dirname "$SP"); R=$(dirname "$(dirname "$A")")
echo "host=$(hostname) repo=$R"
if [ -d "$R/.git" ]; then echo "git HEAD: $(git -C "$R" log --oneline -1 2>&1 | cut -c1-80)"; else echo "git: (not a git repo)"; fi
for f in clone_case.sh run_sweep_v2.sh make_case.sh run_solve.sh post_process.py sweep_packs/run_pack.sh sweep_packs/pack_queue.sh; do
  echo "  $(md5sum "$A/$f" 2>/dev/null | cut -c1-12) $f"
done
python3 - "$SP/packs" <<'PY'
import json, glob, os, sys
bad = []; n = 0
for f in sorted(glob.glob(os.path.join(sys.argv[1], '*.json'))):
    b = os.path.basename(f)
    if 'T1' in b or b.startswith('TA') or b == 'index.json':
        continue
    d = json.load(open(f)); n += 1
    if d['env']['SURF_LEVEL'] != 5:
        bad.append((b, d['env']['SURF_LEVEL']))
print('  packs(non-T1)=%d  SURF!=5: %s' % (n, bad if bad else 'none'))
PY
G="$A/cad/v1/cfd_geom_multi_parallel"
echo "  geom stl: $(ls "$G"/*.stl 2>/dev/null | wc -l)  fin_2 md5: $(md5sum "$G/fin_2.stl" 2>/dev/null | cut -c1-12)  fin_N md5 set: $(md5sum "$G"/fin_*.stl 2>/dev/null | cut -c1-8 | tr '\n' ' ')"
