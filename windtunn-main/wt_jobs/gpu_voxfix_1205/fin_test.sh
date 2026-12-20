#!/bin/bash
# fin_test.sh — fin_2 在 LBM 固体模型中是否存在 (2026-12-05 判决实验)
# 同种子确定性 LBM: 去掉某片舵后 forces.csv 逐位不变 => 该舵根本不在固体模型里
# 对照: 去 fin_1 (必须变) / 去 fin_2 (待判) / fin_2 偏转+10 (待判)  vs  d0
cd ~/fluidx3d_v3/FluidX3D-master/bin || exit 9
mkdir -p fin_test/d0_nofin2 fin_test/d0_nofin1
cp delta_geom/d0/*.stl fin_test/d0_nofin2/ && rm -f fin_test/d0_nofin2/fin_2.stl
cp delta_geom/d0/*.stl fin_test/d0_nofin1/ && rm -f fin_test/d0_nofin1/fin_1.stl
for t in d0 d0_nofin2 d0_nofin1 d2p; do
  case $t in
    d0) G=delta_geom/d0/;;
    d2p) G=delta_geom/d2p/;;
    *) G=fin_test/$t/;;
  esac
  rm -f out/forces_ft_$t.csv
  GEOM_DIR=$G ALPHA=0 BETA=0 NX=220 NU=0.01 V_LBM=0.05 SEED=0 STEPS=30000 TAG=_ft_$t ./FluidX3D > fin_test/$t.log 2>&1
  echo "$t rc=$? md5=$(md5sum out/forces_ft_$t.csv 2>/dev/null | cut -c1-12) rows=$(grep -c . out/forces_ft_$t.csv 2>/dev/null) fins_loaded=$(grep -c 'mesh fin_' fin_test/$t.log)"
done
echo "== last row =="
for t in d0 d0_nofin2 d0_nofin1 d2p; do echo "$t: $(tail -1 out/forces_ft_$t.csv 2>/dev/null)"; done
echo "== mean of last 10 rows (fx,fy,fz) =="
for t in d0 d0_nofin2 d0_nofin1 d2p; do
  echo "$t: $(tail -10 out/forces_ft_$t.csv 2>/dev/null | awk -F, '$1!="t"{x+=$2;y+=$3;z+=$4;n++} END{if(n)printf "fx=%.4f fy=%.4f fz=%.4f", x/n, y/n, z/n}')"
done
exit 0
