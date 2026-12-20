#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only diagnostic for CG positions outside the official 37-45 mm sweep."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import aero_engine as eng


SELECTED_CG_MM = (37, 32, 30, 27, 20)
ALL_CG_MM = tuple(range(-30, 41))
SAFE_Z_MIN_M = 0.85
SAFE_Z_MAX_M = 1.25
SAFE_MARGIN_DEG = 0.5


def as_bool(value):
    return str(value).strip().lower() == "true"


def required_alphas(early_deg, late_deg):
    low = min(0.0, early_deg, late_deg)
    high = max(0.0, early_deg, late_deg)
    values = np.arange(low, high + 1e-9, 0.5)
    return sorted(
        set([0.0, early_deg, late_deg] + [float(value) for value in values])
    )


def load_domain_trajectories(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    trajectories = {}
    for row in rows:
        if as_bool(row["是否使用超出范围数据"]):
            continue
        if float(row["最低速度_mps"]) < 10.0 - 1e-9:
            continue
        if float(row["最高速度_mps"]) > 25.0 + 1e-9:
            continue
        key = (
            float(row["初速度_mps"]),
            float(row["质量_g"]),
            float(row["前段攻角_deg"]),
            float(row["后段攻角_deg"]),
            float(row["攻角切换时刻_s"]),
        )
        trajectories[key] = {
            "V0_mps": key[0],
            "mass_g": key[1],
            "alpha_early_deg": key[2],
            "alpha_late_deg": key[3],
            "t_switch_s": key[4],
            "T_plane_s": float(row["飞行时间_s"]),
            "z_at_D_m": float(row["靶平面高度_m"]),
            "V_at_D_mps": float(row["到达速度_mps"]),
            "V_min_mps": float(row["最低速度_mps"]),
            "V_max_mps": float(row["最高速度_mps"]),
        }
    return list(trajectories.values())


def build_anchors(main_table):
    d0 = main_table.coeffs(20.0, 0.0, 0.0)
    d0_force = eng.force_unit_B(
        0.0, 0.0, d0["CL"], d0["CD"], d0["CY"]
    )
    d0_moment = np.array([d0["Cl"], d0["Cm"], d0["Cn"]])
    anchors = {}
    for row in eng.load_delta_rows():
        nonzero = [
            (index + 1, value)
            for index, value in enumerate(row["fins"])
            if abs(value) > 1e-9
        ]
        if len(nonzero) != 1 or abs(abs(nonzero[0][1]) - 10.0) > 1e-9:
            continue
        fin_index, angle = nonzero[0]
        coeffs = row["coeffs"]
        delta_coeff = (
            np.array([coeffs[4], coeffs[2], coeffs[5]]) - d0_moment
        )
        total = {name: coeffs[index] for index, name in enumerate(eng.COEFFS)}
        total_force = eng.force_unit_B(
            0.0, 0.0, total["CL"], total["CD"], total["CY"]
        )
        anchors.setdefault(fin_index, {})["+" if angle > 0 else "-"] = {
            "dC_ref": delta_coeff,
            "dF_unit": total_force - d0_force,
        }
    return anchors


def build_base_curve(main_table):
    dense_alpha = np.arange(-30.0, 30.0 + 1e-9, 0.05)
    base = []
    for alpha in dense_alpha:
        coeffs = main_table.coeffs(20.0, float(alpha), 0.0)
        force = eng.force_unit_B(
            float(alpha), 0.0, coeffs["CL"], coeffs["CD"], coeffs["CY"]
        )
        moment = np.array([coeffs["Cl"], coeffs["Cm"], coeffs["Cn"]])
        base.append((moment, force))
    return dense_alpha, base


def build_capability(x_com_mm, anchors, dense_alpha, base):
    x_com_m = x_com_mm / 1000.0
    cm_curve = np.asarray(
        [
            eng.shift_coeff_by_x(moment, force, x_com_m)[1]
            for moment, force in base
        ],
        dtype=float,
    )
    item = {
        "x_com_mm": x_com_mm,
        "cm": cm_curve,
        "alpha_dense": dense_alpha,
    }
    for mode in ("PURE_PITCH", "MAX_PITCH"):
        up = eng.optimize_delta(anchors, x_com_m, mode, +1)
        down = eng.optimize_delta(anchors, x_com_m, mode, -1)
        feasible = (cm_curve + up["dCm"] >= -1e-10) & (
            cm_curve + down["dCm"] <= 1e-10
        )
        positive = dense_alpha[feasible & (dense_alpha >= 0.0)]
        negative = dense_alpha[feasible & (dense_alpha <= 0.0)]
        item[mode] = {
            "dCm_min": down["dCm"],
            "dCm_max": up["dCm"],
            "alpha_min_deg": (
                float(np.min(negative)) if len(negative) else None
            ),
            "alpha_max_deg": (
                float(np.max(positive)) if len(positive) else None
            ),
        }
    return item


def score_candidates(trajectories, capability, mode):
    best = None
    best_safe = None
    for trajectory in trajectories:
        alphas = required_alphas(
            trajectory["alpha_early_deg"], trajectory["alpha_late_deg"]
        )
        if not eng.trim_alphas_feasible(capability, mode, alphas):
            continue
        margin = eng.trim_margin_deg(capability, mode, alphas)
        score = (
            trajectory["T_plane_s"],
            -abs(trajectory["z_at_D_m"] - 1.0),
        )
        record = dict(trajectory)
        record["trim_margin_deg"] = margin
        if best is None or score > best[0]:
            best = (score, record)
        if (
            SAFE_Z_MIN_M
            <= trajectory["z_at_D_m"]
            <= SAFE_Z_MAX_M
            and margin >= SAFE_MARGIN_DEG
        ):
            if best_safe is None or score > best_safe[0]:
                best_safe = (score, record)
    return {
        "max": best[1] if best else None,
        "safe": best_safe[1] if best_safe else None,
    }


def main():
    main_table = eng.Table(eng.MAIN_CSV)
    anchors = build_anchors(main_table)
    dense_alpha, base = build_base_curve(main_table)
    trajectories = load_domain_trajectories(HERE / "模块2_扫参命中明细.csv")

    selected = {}
    for x_com_mm in SELECTED_CG_MM:
        capability = build_capability(
            x_com_mm, anchors, dense_alpha, base
        )
        item = {
            "x_com_mm": x_com_mm,
            "envelopes_deg": {
                mode: {
                    "min": capability[mode]["alpha_min_deg"],
                    "max": capability[mode]["alpha_max_deg"],
                }
                for mode in ("PURE_PITCH", "MAX_PITCH")
            },
        }
        for mode in ("PURE_PITCH", "MAX_PITCH"):
            item[mode] = score_candidates(trajectories, capability, mode)
        selected[str(x_com_mm)] = item

    with (HERE / "模块2_无配平限制诊断.json").open(
        encoding="utf-8"
    ) as handle:
        diagnostic_top = json.load(handle)["top"][0]
    required = required_alphas(
        diagnostic_top["alpha_early_deg"],
        diagnostic_top["alpha_late_deg"],
    )
    feasible_pure = []
    feasible_coupled = []
    for x_com_mm in ALL_CG_MM:
        capability = build_capability(
            x_com_mm, anchors, dense_alpha, base
        )
        if eng.trim_alphas_feasible(capability, "PURE_PITCH", required):
            feasible_pure.append(x_com_mm)
        if eng.trim_alphas_feasible(capability, "MAX_PITCH", required):
            feasible_coupled.append(x_com_mm)

    output = {
        "description": (
            "Read-only expanded CG diagnostic using in-domain hit trajectories. "
            "It does not replace the official 37-45 mm sweep."
        ),
        "inputs": {
            "unique_in_domain_hit_trajectories": len(trajectories),
            "selected_cg_mm": list(SELECTED_CG_MM),
            "all_cg_checked_for_2p440_debug_candidate_mm": list(ALL_CG_MM),
            "safe_height_range_m": [SAFE_Z_MIN_M, SAFE_Z_MAX_M],
            "safe_trim_margin_deg": SAFE_MARGIN_DEG,
        },
        "selected_results": selected,
        "debug_2p440_candidate": {
            "trajectory": diagnostic_top,
            "required_alpha_range_deg": [min(required), max(required)],
            "pure_pitch_feasible_cg_mm": feasible_pure,
            "max_pitch_feasible_cg_mm": feasible_coupled,
        },
    }
    path = HERE / "模块2_扩展重心诊断.json"
    with path.open("w", encoding="utf-8") as handle:
        json.dump(eng.clean_json(output), handle, ensure_ascii=False, indent=2)
    print(path)


if __name__ == "__main__":
    main()
