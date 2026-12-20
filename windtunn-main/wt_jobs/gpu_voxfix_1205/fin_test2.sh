#!/bin/bash
# fin_test2.sh — 体素化修复后的力学验证 (2026-12-05): 同种子确定性 LBM, nx220 30k 步
#   A/B: d0 legacy(残缺几何) vs d0 union(修复)      fin_test 复测(union): 去 fin_1 / 去 fin_2 / fin_2+10° vs d0
cd ~/fluidx3d_v3/FluidX3D-master/bin || exit 9
mkdir -p fin_test/d0_nofin2 fin_test/d0_nofin1
cp delta_geom/d0/*.stl fin_test/d0_nofin2/ && rm -f fin_test/d0_nofin2/fin_2.stl
cp delta_geom/d0/*.stl fin_test/d0_nofin1/ && rm -f fin_test/d0_nofin1/fin_1.stl
run() { # <tag> <geomdir> <legacy:0|1>
  rm -f out/forces_$1.csv
  if [ "$3" = "1" ]; then
    VOX_LEGACY=1 GEOM_DIR=$2 ALPHA=0 BETA=0 NX=220 NU=0.01 V_LBM=0.05 SEED=0 STEPS=30000 TAG=_$1 ./FluidX3D > fin_test/$1.log 2>&1
  else
    GEOM_DIR=$2 ALPHA=0 BETA=0 NX=220 NU=0.01 V_LBM=0.05 SEED=0 STEPS=30000 TAG=_$1 ./FluidX3D > fin_test/$1.log 2>&1
  fi
  echo "$1 rc=$? $(grep SOLID_COM fin_test/$1.log | cut -c1-60)"
}
run u_d0        delta_geom/d0/ 0
run l_d0        delta_geom/d0/ 1
run u_d0_nofin2 fin_test/d0_nofin2/ 0
run u_d0_nofin1 fin_test/d0_nofin1/ 0
run u_d2p       delta_geom/d2p/ 0
echo "== mean of last 20 rows (fx,fy,fz,tx,ty,tz) =="
for t in l_d0 u_d0 u_d0_nofin2 u_d0_nofin1 u_d2p; do
  echo "$t: $(tail -20 out/forces_$t.csv | awk -F, '$1!="t"{x+=$2;y+=$3;z+=$4;a+=$5;b+=$6;c+=$7;n++} END{if(n)printf "fx=%.4f fy=%.4f fz=%.4f tx=%.2f ty=%.2f tz=%.2f", x/n, y/n, z/n, a/n, b/n, c/n}')"
done
