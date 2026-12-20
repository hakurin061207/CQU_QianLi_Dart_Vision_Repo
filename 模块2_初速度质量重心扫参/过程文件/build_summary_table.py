#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the compact 16 x 9 x 9 summary table from saved trajectories."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
MODULE_DIR = HERE.parent
sys.path.insert(0, str(HERE))

import aero_engine as eng


def as_bool(value):
    return str(value).strip().lower() == "true"


def load_records(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    records = []
    for row in rows:
        records.append(
            {
                "V0_mps": float(row["V0_mps"]),
                "mass_g": float(row["mass_g"]),
                "alpha_early_deg": float(row["alpha_early_deg"]),
                "alpha_late_deg": float(row["alpha_late_deg"]),
                "t_switch_s": float(row["t_switch_s"]),
                "reached_plane": as_bool(row["reached_plane"]),
                "hit_window": as_bool(row["hit_window"]),
                "T_plane_s": float(row["T_plane_s"]),
                "z_at_D_m": float(row["z_at_D_m"]),
                "V_at_D_mps": float(row["V_at_D_mps"]),
                "V_min_mps": float(row["V_min_mps"]),
                "V_max_mps": float(row["V_max_mps"]),
                "used_legacy_table": as_bool(row["used_legacy_table"]),
                "used_out_of_range_data": as_bool(
                    row["used_out_of_range_data"]
                ),
                "source_sequence": row["source_sequence"],
            }
        )
    return records


def required_alphas(record):
    low = min(
        0.0, record["alpha_early_deg"], record["alpha_late_deg"]
    )
    high = max(
        0.0, record["alpha_early_deg"], record["alpha_late_deg"]
    )
    values = np.arange(low, high + 1e-9, 0.5)
    return sorted(
        set(
            [0.0, record["alpha_early_deg"], record["alpha_late_deg"]]
            + [float(value) for value in values]
        )
    )


def rank_record(record, trim_item, in_domain):
    alphas = required_alphas(record)
    pure_ok = eng.trim_alphas_feasible(
        trim_item, "PURE_PITCH", alphas
    )
    coupled_ok = eng.trim_alphas_feasible(trim_item, "MAX_PITCH", alphas)
    pure_margin = eng.trim_margin_deg(trim_item, "PURE_PITCH", alphas)
    coupled_margin = eng.trim_margin_deg(trim_item, "MAX_PITCH", alphas)

    if record["hit_window"] and in_domain and pure_ok:
        rank = 4
        result = "有效_纯俯仰命中"
    elif record["hit_window"] and in_domain and coupled_ok:
        rank = 3
        result = "有效_需偏航滚转耦合"
    elif record["hit_window"] and in_domain:
        rank = 2
        result = "命中_但无法配平"
    elif record["hit_window"]:
        rank = 1
        result = "命中_但使用超范围数据"
    elif record["reached_plane"]:
        rank = 0
        result = "未命中_靶平面离靶高最近"
    else:
        rank = -1
        result = "未到达靶平面"

    if rank >= 1:
        secondary = record["T_plane_s"]
    elif rank == 0:
        secondary = -abs(record["z_at_D_m"] - 1.0)
    else:
        secondary = 0.0

    return (rank, secondary), {
        "纯俯仰可配平": pure_ok,
        "纯俯仰攻角余量_deg": round(pure_margin, 4),
        "允许偏航滚转耦合可配平": coupled_ok,
        "耦合攻角余量_deg": round(coupled_margin, 4),
        "结果分类": result,
    }


def main():
    records = load_records(HERE / "模块2_全量轨迹.csv")
    table = eng.Table(eng.MAIN_CSV)
    capability = eng.build_trim_capability(table)
    speeds = [float(value) for value in range(10, 26)]
    masses = [round(163.3 + 5.0 * index, 1) for index in range(9)]
    cg_values = [round(eng.CG_MIN_M + 0.001 * index, 6) for index in range(9)]

    selected = {}
    selected_score = {}
    for record in records:
        speed = round(record["V0_mps"], 1)
        mass = round(record["mass_g"], 1)
        if speed not in speeds or mass not in masses:
            continue
        in_domain = bool(
            not record["used_out_of_range_data"]
            and record["V_min_mps"] >= 10.0 - 1e-9
            and record["V_max_mps"] <= 25.0 + 1e-9
        )
        for cg_m in cg_values:
            score, trim = rank_record(
                record, capability["by_cg"][cg_m], in_domain
            )
            key = (speed, mass, round(cg_m * 1000.0, 3))
            if key not in selected_score or score > selected_score[key]:
                selected_score[key] = score
                reached = record["reached_plane"]
                selected[key] = {
                    "初速度_mps": speed,
                    "质量_g": mass,
                    "重心_mm": key[2],
                    "结果分类": trim["结果分类"],
                    "是否命中靶窗": record["hit_window"],
                    "靶平面高度_m": (
                        round(record["z_at_D_m"], 6) if reached else ""
                    ),
                    "飞行时间_s": (
                        round(record["T_plane_s"], 6) if reached else ""
                    ),
                    "到达速度_mps": (
                        round(record["V_at_D_mps"], 6) if reached else ""
                    ),
                    "最低速度_mps": round(record["V_min_mps"], 6),
                    "最高速度_mps": round(record["V_max_mps"], 6),
                    "前段攻角_deg": record["alpha_early_deg"],
                    "后段攻角_deg": record["alpha_late_deg"],
                    "攻角切换时刻_s": record["t_switch_s"],
                    "是否使用旧表": record["used_legacy_table"],
                    "是否使用超出范围数据": record[
                        "used_out_of_range_data"
                    ],
                    "数据来源路径": record["source_sequence"],
                    "纯俯仰可配平": trim["纯俯仰可配平"],
                    "纯俯仰攻角余量_deg": trim["纯俯仰攻角余量_deg"],
                    "允许偏航滚转耦合可配平": trim[
                        "允许偏航滚转耦合可配平"
                    ],
                    "耦合攻角余量_deg": trim["耦合攻角余量_deg"],
                }

    rows = []
    for speed in speeds:
        for mass in masses:
            for cg_m in cg_values:
                key = (speed, mass, round(cg_m * 1000.0, 3))
                if key in selected:
                    rows.append(selected[key])
                    continue
                rows.append(
                    {
                        "初速度_mps": speed,
                        "质量_g": mass,
                        "重心_mm": key[2],
                        "结果分类": "未仿真到",
                        "是否命中靶窗": False,
                        "靶平面高度_m": "",
                        "飞行时间_s": "",
                        "到达速度_mps": "",
                        "最低速度_mps": "",
                        "最高速度_mps": "",
                        "前段攻角_deg": "",
                        "后段攻角_deg": "",
                        "攻角切换时刻_s": "",
                        "是否使用旧表": speed > 20.0,
                        "是否使用超出范围数据": False,
                        "数据来源路径": "",
                        "纯俯仰可配平": False,
                        "纯俯仰攻角余量_deg": "",
                        "允许偏航滚转耦合可配平": False,
                        "耦合攻角余量_deg": "",
                    }
                )

    output = MODULE_DIR / "模块2_扫参总表.csv"
    eng.write_csv(output, list(rows[0].keys()), rows)
    print(f"wrote {output}: {len(rows)} rows")


if __name__ == "__main__":
    main()
