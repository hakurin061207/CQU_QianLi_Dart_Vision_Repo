#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""舵效批后处理包装: 复用 post_process.py 六系数计算, 从 delta_cases.csv 读 fin 角
替换其硬编码的 de=da=dr=0 占位, 产出舵效表行.

  用法: delta_post.py <case_dir> <tag> [--cases-csv ...] [--out .../delta_table_t1q.csv]
                       [--mass-props .../mass_properties.json]

行格式: tag,fin1,fin2,fin3,fin4,V,alpha,beta,CL,CD,Cm,CY,Cl,Cn
  fin1..fin4 = delta_cases.csv 中该 tag 的 d1..d4 (deg, Rodrigues 偏转角)
  六系数口径与 aero_table 完全一致 (同 post_process.py: 风轴系数, 力矩参考 mass_properties com_B)
不污染 aero_table — 内部调 post_process.py 不带 --out.
"""
import argparse
import csv
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case")
    ap.add_argument("tag")
    ap.add_argument("--cases-csv",
                    default=os.path.expanduser("~/fluidx3d_v3/FluidX3D-master/bin/delta_geom/delta_cases.csv"))
    ap.add_argument("--out", default=os.path.expanduser("~/sweep_delta/delta_table_t1q.csv"))
    ap.add_argument("--mass-props", default=os.path.join(HERE, "cad/v1/cfd/mass_properties.json"))
    args = ap.parse_args()

    case = os.path.abspath(args.case)
    rj = os.path.join(case, "results.json")

    # fin 偏转角 (deg): delta_cases.csv 列 tag,d1,d2,d3,d4,note
    fins = None
    with open(args.cases_csv, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["tag"] == args.tag:
                fins = [float(row["d1"]), float(row["d2"]), float(row["d3"]), float(row["d4"])]
                break
    if fins is None:
        sys.exit("tag %s 不在 %s" % (args.tag, args.cases_csv))

    # 复用 post_process 计算逻辑: forces -> 风轴六系数 -> results.json (断点续跑凭据)
    subprocess.run([sys.executable, os.path.join(HERE, "post_process.py"), case,
                    "--mass-props", args.mass_props, "--json", rj], check=True)

    with open(rj, encoding="utf-8") as f:
        blob = json.load(f)
    c = blob["coeffs"]

    # 系数口径元数据 (与 aero_table 表头注释同款, 防口径脱钩)
    s_ref = l_ref = rho = "?"
    with open(os.path.join(case, "CASEINFO"), encoding="utf-8") as f:
        for line in f:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                if k == "S_ref":
                    s_ref = v
                elif k == "L_ref":
                    l_ref = v
                elif k == "rho":
                    rho = v

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    new = not os.path.exists(args.out)
    fres = float(blob.get("residual_rel", -1))
    with open(args.out, "a", encoding="utf-8") as f:
        if new:
            f.write("# source: delta_geom/<tag> (Rodrigues fin deflection) x airframe-sweep OpenFOAM"
                    " — 舵效加急批 T1q 2026-11-15, V20 alpha0 beta0\n")
            f.write("# mesh: SURF_LEVEL=5 FIN_LEVEL=7 BOX_LEVEL=3 (主线口径 2026-12-07 v5 重算) addLayers=false"
                    " (T0 同族无层口径) | endTime=600 (|a|=0 家规档, 主会话 11-15 裁决;"
                    " 卡面 1500 为 15° 档笔误) | 双道 np=7x2\n")
            f.write("# 窗口口径差: 本批尾段时均窗 420-600; d0 基线引用 T0 表 (0,0,V20) 行为"
                    " ET1500 窗口 450-1500 — Fy 周期 20-40 步, 周期信号均值与窗口无关,"
                    " 口径差供 delta-mode 消费方知悉\n")
            f.write("# S_REF=%s L_REF=%s RHO=%s — 六系数口径同 post_process.py/aero_table,"
                    " 力矩参考 mass_properties com_B; de/da/dr 占位换 fin1..fin4 实测偏角;"
                    " 每例 residual_rel 见各自 results.json\n"
                    % (s_ref, l_ref, rho))
            f.write("tag,fin1,fin2,fin3,fin4,V,alpha,beta,CL,CD,Cm,CY,Cl,Cn\n")
        f.write("%s,%.1f,%.1f,%.1f,%.1f,%.4f,%.4f,%.4f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f\n"
                % (args.tag, fins[0], fins[1], fins[2], fins[3],
                   c["V"], c["alpha"], c["beta"],
                   c["CL"], c["CD"], c["Cm"], c["CY"], c["Cl"], c["Cn"]))
        if fres > 0.05:
            f.write("# WARN %s residual_rel=%.3f (>0.05 尾段力振荡未收敛 — 消费方自行判断)\n"
                    % (args.tag, fres))
    print("delta row -> %s | %s fins=%s | CL=%+.5f CD=%+.5f Cm=%+.5f CY=%+.5f Cl=%+.5f Cn=%+.5f | Fres=%.3f"
          % (args.out, args.tag, fins,
             c["CL"], c["CD"], c["Cm"], c["CY"], c["Cl"], c["Cn"], blob.get("residual_rel", -1)))


if __name__ == "__main__":
    main()
