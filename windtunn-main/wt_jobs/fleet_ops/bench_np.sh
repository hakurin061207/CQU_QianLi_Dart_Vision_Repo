#!/bin/bash
# bench_np.sh — foamRun 并行效率微基准: 从现成 case 复制网格/0 场, 跑 STEPS 步, 报告稳态 s/step (末 20 步 ExecutionTime 差)
# 用法: bash bench_np.sh <SRC_CASE> <NP> <STEPS> <ID>      (并发测试时各实例用不同 ID)
# 与产线同款: 同 bashrc 链 / 同 MPI 参数 / 同 decomposePar -force / 保留 functions 后处理对象
SRC=${1:?}; NP=${2:?}; STEPS=${3:-50}; ID=${4:-s}
if [ -f /opt/openfoam12/etc/bashrc ]; then FOAM_ENV=/opt/openfoam12/etc/bashrc
elif [ -f "$HOME/OpenFOAM-12/etc/bashrc" ]; then FOAM_ENV="$HOME/OpenFOAM-12/etc/bashrc"
elif [ -f /usr/lib/openfoam/openfoam12/etc/bashrc ]; then FOAM_ENV=/usr/lib/openfoam/openfoam12/etc/bashrc
else echo "NO-FOAM-ENV"; exit 1; fi
set +u; source "$FOAM_ENV" 2>/dev/null; set -u
if mpirun --version 2>&1 | grep -q "Open MPI"; then MPI_ARGS="--allow-run-as-root --oversubscribe"; else MPI_ARGS="-iface lo"; fi
unset DISPLAY; export HWLOC_COMPONENTS=-gl
B="$HOME/bench/np${NP}_${ID}"
rm -rf "$B"; mkdir -p "$B"
cp -r "$SRC/constant" "$SRC/0" "$SRC/system" "$B"/
sed -i "s/^endTime .*/endTime         $STEPS;/" "$B/system/controlDict"
sed -i "s/^writeInterval .*/writeInterval     $STEPS;/" "$B/system/controlDict"
sed -i "s/^startFrom .*/startFrom       startTime;/" "$B/system/controlDict"
sed -i "s/^numberOfSubdomains .*/numberOfSubdomains $NP;/" "$B/system/decomposeParDict"
cd "$B" || exit 1
T0=$(date +%s)
decomposePar -force > log.decomposePar 2>&1
mpirun $MPI_ARGS -np "$NP" foamRun -parallel > log.foamRun 2>&1
RC=$?
T1=$(date +%s)
python3 - "$B/log.foamRun" "$NP" "$ID" "$RC" $((T1 - T0)) <<'PY'
import re, sys
txt = open(sys.argv[1], errors='replace').read()
steps = re.findall(r'^Time = (\d+)', txt, re.M)
ex = re.findall(r'ExecutionTime = ([\d.]+) s', txt)
if len(ex) >= 21:
    a, b = len(ex) - 21, len(ex) - 1
    print('BENCH NP=%-3s id=%-2s %.3f s/step (末20步, 共%s步, 求解%.0fs, 全程%ss)' % (
        sys.argv[2], sys.argv[3], (float(ex[b]) - float(ex[a])) / 20,
        steps[-1] if steps else 0, float(ex[-1]), sys.argv[5]))
else:
    print('BENCH NP=%s id=%s FAILED rc=%s exec_samples=%d' % (sys.argv[2], sys.argv[3], sys.argv[4], len(ex)))
PY
rm -rf "$B"
