#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rewrite of module-2 sweep with the full V=10..25 m/s domain."""

from __future__ import annotations

import json
import math
from itertools import product
from pathlib import Path

import numpy as np

import aero_engine as eng


HERE = Path(__file__).resolve().parent
MODULE_DIR = HERE.parent
CG_VALUES = [round(eng.CG_MIN_M + 0.001 * i, 6) for i in range(9)]


def batch_to_records(V0v, massv, aev, alv, tsv, aero):
    batch = eng.simulate_batch(V0v, massv, aev, alv, tsv, aero)
    records = []
    for i in range(len(V0v)):
        records.append(
            {
                "V0_mps": float(V0v[i]),
                "mass_kg": float(massv[i]),
                "mass_g": round(float(massv[i]) * 1000.0, 1),
                "alpha_early_deg": float(aev[i]),
                "alpha_late_deg": float(alv[i]),
                "t_switch_s": float(tsv[i]),
                "reached_plane": bool(batch["reached_plane"][i]),
                "hit_window": bool(batch["hit_window"][i]),
                "T_plane_s": float(batch["T_plane_s"][i]),
                "z_at_D_m": float(batch["z_at_D_m"][i]),
                "V_at_D_mps": float(batch["V_at_D_mps"][i]),
                "gamma_at_D_deg": float(batch["gamma_at_D_deg"][i]),
                "z_max_m": float(batch["z_max_m"][i]),
                "V_min_mps": float(batch["V_min_mps"][i]),
                "V_max_mps": float(batch["V_max_mps"][i]),
                "used_legacy_table": bool(batch["used_legacy_table"][i]),
                "used_out_of_range_data": bool(
                    batch["used_out_of_range_data"][i]
                ),
                "source_sequence": str(batch["source_sequence"][i]),
            }
        )
    return records


def run_grid(V_GRID, MASS_GRID, AE_GRID, AL_GRID, TS_GRID, aero):
    V0g, massg, aeg, alg, tsg = np.meshgrid(
        V_GRID, MASS_GRID, AE_GRID, AL_GRID, TS_GRID, indexing="ij"
    )
    return batch_to_records(
        V0g.ravel(),
        massg.ravel(),
        aeg.ravel(),
        alg.ravel(),
        tsg.ravel(),
        aero,
    )


def trajectory_key(row):
    return (
        row["初速度_mps"],
        row["质量_g"],
        row["前段攻角_deg"],
        row["后段攻角_deg"],
        row["攻角切换时刻_s"],
    )


def make_hit_rows(records, cap):
    hit_rows = []
    for tr in records:
        if not tr["hit_window"]:
            continue
        alpha_required = sorted(
            set(
                [0.0, tr["alpha_early_deg"], tr["alpha_late_deg"]]
                + list(
                    np.arange(
                        min(
                            0.0,
                            tr["alpha_early_deg"],
                            tr["alpha_late_deg"],
                        ),
                        max(
                            0.0,
                            tr["alpha_early_deg"],
                            tr["alpha_late_deg"],
                        )
                        + 1e-9,
                        0.5,
                    )
                )
            )
        )
        in_domain = bool(
            not tr["used_out_of_range_data"]
            and tr["V_min_mps"] >= 10.0 - 1e-9
            and tr["V_max_mps"] <= 25.0 + 1e-9
        )
        for x_com in CG_VALUES:
            item = cap["by_cg"][x_com]
            pure_ok = eng.trim_alphas_feasible(
                item, "PURE_PITCH", alpha_required
            )
            coupled_ok = eng.trim_alphas_feasible(
                item, "MAX_PITCH", alpha_required
            )
            pure_margin = eng.trim_margin_deg(
                item, "PURE_PITCH", alpha_required
            )
            coupled_margin = eng.trim_margin_deg(
                item, "MAX_PITCH", alpha_required
            )
            valid_pure = bool(in_domain and pure_ok)
            valid_coupled = bool(in_domain and coupled_ok)
            if valid_pure:
                candidate_class = "有效_纯俯仰命中"
            elif valid_coupled:
                candidate_class = "有效_需偏航滚转耦合"
            elif not in_domain:
                candidate_class = "命中_但使用超范围数据"
            else:
                candidate_class = "命中_但舵面无法配平"
            hit_rows.append(
                {
                    "初速度_mps": round(tr["V0_mps"], 4),
                    "质量_g": tr["mass_g"],
                    "重心_mm": round(x_com * 1000.0, 3),
                    "靶平面高度_m": round(tr["z_at_D_m"], 6),
                    "飞行时间_s": round(tr["T_plane_s"], 6),
                    "到达速度_mps": round(tr["V_at_D_mps"], 6),
                    "最低速度_mps": round(tr["V_min_mps"], 6),
                    "最高速度_mps": round(tr["V_max_mps"], 6),
                    "前段攻角_deg": tr["alpha_early_deg"],
                    "后段攻角_deg": tr["alpha_late_deg"],
                    "攻角切换时刻_s": round(tr["t_switch_s"], 4),
                    "最高点_m": round(tr["z_max_m"], 6),
                    "是否命中靶窗": tr["hit_window"],
                    "是否使用旧表": tr["used_legacy_table"],
                    "是否使用超出范围数据": tr[
                        "used_out_of_range_data"
                    ],
                    "数据来源路径": tr["source_sequence"],
                    "纯俯仰可配平": pure_ok,
                    "允许偏航滚转耦合可配平": coupled_ok,
                    "纯俯仰可配平攻角下限_deg": item["PURE_PITCH"][
                        "alpha_min_deg"
                    ],
                    "纯俯仰可配平攻角上限_deg": item["PURE_PITCH"][
                        "alpha_max_deg"
                    ],
                    "纯俯仰攻角余量_deg": round(pure_margin, 4),
                    "耦合可配平攻角下限_deg": item["MAX_PITCH"][
                        "alpha_min_deg"
                    ],
                    "耦合可配平攻角上限_deg": item["MAX_PITCH"][
                        "alpha_max_deg"
                    ],
                    "耦合攻角余量_deg": round(coupled_margin, 4),
                    "舵效锚点外推": True,
                    "有效纯俯仰方案": valid_pure,
                    "有效耦合方案": valid_coupled,
                    "候选分类": candidate_class,
                }
            )
    return hit_rows


def summarize_matrix(records, cap, V_GRID, MASS_GRID):
    target_v = {round(v, 1) for v in V_GRID}
    target_m = {round(m * 1000.0, 1) for m in MASS_GRID}
    best = {}
    best_score = {}
    for tr in records:
        v = round(tr["V0_mps"], 1)
        m = round(tr["mass_g"], 1)
        if v not in target_v or m not in target_m:
            continue
        alpha_required = sorted(
            set(
                [0.0, tr["alpha_early_deg"], tr["alpha_late_deg"]]
                + list(
                    np.arange(
                        min(
                            0.0,
                            tr["alpha_early_deg"],
                            tr["alpha_late_deg"],
                        ),
                        max(
                            0.0,
                            tr["alpha_early_deg"],
                            tr["alpha_late_deg"],
                        )
                        + 1e-9,
                        0.5,
                    )
                )
            )
        )
        in_domain = bool(
            not tr["used_out_of_range_data"]
            and tr["V_min_mps"] >= 10.0 - 1e-9
            and tr["V_max_mps"] <= 25.0 + 1e-9
        )
        for x_com in CG_VALUES:
            item = cap["by_cg"][x_com]
            pure_ok = eng.trim_alphas_feasible(
                item, "PURE_PITCH", alpha_required
            )
            coupled_ok = eng.trim_alphas_feasible(
                item, "MAX_PITCH", alpha_required
            )
            pure_margin = eng.trim_margin_deg(
                item, "PURE_PITCH", alpha_required
            )
            coupled_margin = eng.trim_margin_deg(
                item, "MAX_PITCH", alpha_required
            )
            if tr["hit_window"] and in_domain and pure_ok:
                rank = 4
                result_class = "最佳_纯俯仰命中"
            elif tr["hit_window"] and in_domain and coupled_ok:
                rank = 3
                result_class = "最佳_需偏航滚转耦合"
            elif tr["hit_window"] and in_domain:
                rank = 2
                result_class = "最佳_命中但无法配平"
            elif tr["hit_window"]:
                rank = 1
                result_class = "最佳_命中但使用超范围数据"
            elif tr["reached_plane"]:
                rank = 0
                result_class = "未命中_最近靶高"
            else:
                rank = -1
                result_class = "未到达靶平面"
            if rank >= 1:
                secondary = tr["T_plane_s"]
            elif rank == 0:
                secondary = -abs(tr["z_at_D_m"] - 1.0)
            else:
                secondary = 0.0
            score = (rank, secondary)
            key = (v, m, round(x_com * 1000.0, 3))
            if key not in best_score or score > best_score[key]:
                best_score[key] = score
                best[key] = {
                    "初速度_mps": v,
                    "质量_g": m,
                    "重心_mm": round(x_com * 1000.0, 3),
                    "是否到达靶平面": tr["reached_plane"],
                    "靶平面高度_m": (
                        round(tr["z_at_D_m"], 6)
                        if tr["reached_plane"]
                        else ""
                    ),
                    "飞行时间_s": (
                        round(tr["T_plane_s"], 6)
                        if tr["reached_plane"]
                        else ""
                    ),
                    "到达速度_mps": (
                        round(tr["V_at_D_mps"], 6)
                        if tr["reached_plane"]
                        else ""
                    ),
                    "最低速度_mps": round(tr["V_min_mps"], 6),
                    "最高速度_mps": round(tr["V_max_mps"], 6),
                    "前段攻角_deg": tr["alpha_early_deg"],
                    "后段攻角_deg": tr["alpha_late_deg"],
                    "攻角切换时刻_s": round(tr["t_switch_s"], 4),
                    "最高点_m": round(tr["z_max_m"], 6),
                    "是否命中靶窗": tr["hit_window"],
                    "是否使用旧表": tr["used_legacy_table"],
                    "是否使用超出范围数据": tr[
                        "used_out_of_range_data"
                    ],
                    "数据来源路径": tr["source_sequence"],
                    "纯俯仰可配平": pure_ok,
                    "允许偏航滚转耦合可配平": coupled_ok,
                    "纯俯仰攻角余量_deg": round(pure_margin, 4),
                    "耦合攻角余量_deg": round(coupled_margin, 4),
                    "结果分类": result_class,
                }
    for v in sorted(target_v):
        for m in sorted(target_m):
            for x_com in CG_VALUES:
                key = (v, m, round(x_com * 1000.0, 3))
                if key not in best:
                    best[key] = {
                        "初速度_mps": v,
                        "质量_g": m,
                        "重心_mm": key[2],
                        "是否到达靶平面": False,
                        "靶平面高度_m": "",
                        "飞行时间_s": "",
                        "到达速度_mps": "",
                        "最低速度_mps": "",
                        "最高速度_mps": "",
                        "前段攻角_deg": "",
                        "后段攻角_deg": "",
                        "攻角切换时刻_s": "",
                        "最高点_m": "",
                        "是否命中靶窗": False,
                        "是否使用旧表": v > 20.0,
                        "是否使用超出范围数据": False,
                        "数据来源路径": "",
                        "纯俯仰可配平": False,
                        "允许偏航滚转耦合可配平": False,
                        "纯俯仰攻角余量_deg": "",
                        "耦合攻角余量_deg": "",
                        "结果分类": "未仿真到",
                    }
    return [best[k] for k in sorted(best)]


def best_per_trajectory(rows, condition):
    grouped = {}
    for row in rows:
        if not condition(row):
            continue
        grouped.setdefault(trajectory_key(row), []).append(row)
    chosen = [
        max(group, key=lambda r: r["重心_mm"]) for group in grouped.values()
    ]
    chosen.sort(
        key=lambda r: (
            -r["飞行时间_s"],
            abs(r["靶平面高度_m"] - 1.0),
        )
    )
    return chosen


def is_pure(row):
    return bool(row["有效纯俯仰方案"])


def is_coupled(row):
    return bool(row["有效耦合方案"])


def is_pure_safe(row):
    return (
        is_pure(row)
        and row["纯俯仰攻角余量_deg"] >= 0.5
        and 0.85 <= row["靶平面高度_m"] <= 1.25
    )


def is_coupled_safe(row):
    return (
        is_coupled(row)
        and row["耦合攻角余量_deg"] >= 0.5
        and 0.85 <= row["靶平面高度_m"] <= 1.25
    )


def row_score(row):
    return (row["飞行时间_s"], -abs(row["靶平面高度_m"] - 1.0))


def refine_seed(row, condition, unique_records, aero, cap):
    """Coordinate refinement around one coarse seed."""

    current = dict(row)
    for _ in range(2):
        dims = [
            (
                "V0",
                np.arange(
                    max(10.0, current["初速度_mps"] - 0.8),
                    min(25.0, current["初速度_mps"] + 0.8) + 1e-9,
                    0.1,
                ),
            ),
            (
                "mass_g",
                np.arange(
                    max(163.3, current["质量_g"] - 5.0),
                    min(203.3, current["质量_g"] + 5.0) + 1e-9,
                    1.0,
                ),
            ),
            (
                "alpha_early_deg",
                np.arange(
                    max(-15.0, current["前段攻角_deg"] - 2.5),
                    min(15.0, current["前段攻角_deg"] + 2.5) + 1e-9,
                    0.5,
                ),
            ),
            (
                "alpha_late_deg",
                np.arange(
                    max(-15.0, current["后段攻角_deg"] - 2.5),
                    min(15.0, current["后段攻角_deg"] + 2.5) + 1e-9,
                    0.5,
                ),
            ),
            (
                "t_switch_s",
                np.arange(
                    max(0.2, current["攻角切换时刻_s"] - 0.25),
                    min(2.4, current["攻角切换时刻_s"] + 0.25) + 1e-9,
                    0.05,
                ),
            ),
        ]
        for dim_name, values in dims:
            params = []
            for val in values:
                params.append(
                    [
                        current["初速度_mps"],
                        current["质量_g"] / 1000.0,
                        current["前段攻角_deg"],
                        current["后段攻角_deg"],
                        current["攻角切换时刻_s"],
                    ]
                )
                idx = {
                    "V0": 0,
                    "mass_g": 1,
                    "alpha_early_deg": 2,
                    "alpha_late_deg": 3,
                    "t_switch_s": 4,
                }[dim_name]
                params[-1][idx] = (
                    val / 1000.0 if dim_name == "mass_g" else val
                )
            arr = np.asarray(params, dtype=float)
            recs = batch_to_records(
                arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3], arr[:, 4], aero
            )
            for rec in recs:
                unique_records[
                    (
                        round(rec["V0_mps"], 4),
                        round(rec["mass_g"], 2),
                        round(rec["alpha_early_deg"], 3),
                        round(rec["alpha_late_deg"], 3),
                        round(rec["t_switch_s"], 4),
                    )
                ] = rec
            candidates = best_per_trajectory(
                make_hit_rows(recs, cap), condition
            )
            for cand in candidates:
                if row_score(cand) > row_score(current):
                    current = cand
    return current


def main():
    main_table = eng.Table(eng.MAIN_CSV)
    legacy_table = eng.Table(eng.LEGACY_CSV)
    main_slice = eng.build_slice(main_table, 0.0)
    legacy_slice = eng.build_slice(legacy_table, 0.0)
    aero = eng.HybridAero(main_slice, legacy_slice)
    cap = eng.build_trim_capability(main_table)

    V_GRID = [float(v) for v in range(10, 26)]
    MASS_GRID = [round(0.1633 + 0.005 * i, 4) for i in range(9)]
    AE_GRID = [-15.0, -10.0, -5.0, 0.0, 5.0, 10.0, 15.0]
    AL_GRID = [-15.0, -10.0, -5.0, 0.0, 5.0, 10.0, 15.0]
    TS_GRID = [0.3, 0.7, 1.1, 1.6, 2.2]

    coarse_records = run_grid(
        V_GRID, MASS_GRID, AE_GRID, AL_GRID, TS_GRID, aero
    )
    V_SEAM = [20.0, 20.1, 20.2, 20.3, 20.4]
    MASS_SEAM = MASS_GRID
    AE_SEAM = [-11.0, -10.5, -10.0, -9.5, -9.0]
    AL_SEAM = [-12.0, -11.5, -10.0, -7.0, 0.0]
    TS_SEAM = [0.3, 0.5, 0.7, 1.0, 1.4]
    seam_records = run_grid(
        V_SEAM, MASS_SEAM, AE_SEAM, AL_SEAM, TS_SEAM, aero
    )
    unique_records = {}
    for rec in coarse_records + seam_records:
        unique_records[
            (
                round(rec["V0_mps"], 4),
                round(rec["mass_g"], 2),
                round(rec["alpha_early_deg"], 3),
                round(rec["alpha_late_deg"], 3),
                round(rec["t_switch_s"], 4),
            )
        ] = rec

    coarse_rows = make_hit_rows(coarse_records + seam_records, cap)
    seeds = []
    seed_tags = {}
    for tag, condition, limit in (
        ("pure", is_pure, 10),
        ("coupled", is_coupled, 10),
        ("pure_safe", is_pure_safe, 5),
        ("coupled_safe", is_coupled_safe, 5),
        (
            "pure_old",
            lambda r: is_pure(r) and r["是否使用旧表"],
            5,
        ),
        (
            "coupled_old",
            lambda r: is_coupled(r) and r["是否使用旧表"],
            5,
        ),
        (
            "pure_old_safe",
            lambda r: is_pure_safe(r) and r["是否使用旧表"],
            5,
        ),
        (
            "coupled_old_safe",
            lambda r: is_coupled_safe(r) and r["是否使用旧表"],
            5,
        ),
    ):
        for row in best_per_trajectory(coarse_rows, condition)[:limit]:
            key = (tag, trajectory_key(row))
            if key in seed_tags:
                continue
            seed_tags[key] = True
            seeds.append((tag, condition, row))

    refined_seed_rows = []
    for tag, condition, seed in seeds:
        refined_seed_rows.append(
            (
                tag,
                refine_seed(seed, condition, unique_records, aero, cap),
            )
        )

    records = list(unique_records.values())
    hit_rows = make_hit_rows(records, cap)
    hit_rows.sort(
        key=lambda r: (
            r["初速度_mps"],
            r["质量_g"],
            r["重心_mm"],
            r["前段攻角_deg"],
            r["后段攻角_deg"],
            r["攻角切换时刻_s"],
        )
    )

    pure_unique = best_per_trajectory(hit_rows, is_pure)
    coupled_unique = best_per_trajectory(hit_rows, is_coupled)
    pure_robust = best_per_trajectory(
        hit_rows,
        lambda r: is_pure(r) and 0.90 <= r["靶平面高度_m"] <= 1.20,
    )
    coupled_robust = best_per_trajectory(
        hit_rows,
        lambda r: is_coupled(r) and 0.90 <= r["靶平面高度_m"] <= 1.20,
    )
    pure_safe = best_per_trajectory(hit_rows, is_pure_safe)
    coupled_safe = best_per_trajectory(hit_rows, is_coupled_safe)
    pure_old = best_per_trajectory(
        hit_rows, lambda r: is_pure(r) and r["是否使用旧表"]
    )
    coupled_old = best_per_trajectory(
        hit_rows, lambda r: is_coupled(r) and r["是否使用旧表"]
    )
    pure_old_safe = best_per_trajectory(
        hit_rows, lambda r: is_pure_safe(r) and r["是否使用旧表"]
    )
    coupled_old_safe = best_per_trajectory(
        hit_rows, lambda r: is_coupled_safe(r) and r["是否使用旧表"]
    )

    def best_by_mass(rows):
        out = {}
        for row in rows:
            out.setdefault(row["质量_g"], row)
        return [out[k] for k in sorted(out)]

    def best_by_speed(rows):
        out = {}
        for row in rows:
            out.setdefault(row["初速度_mps"], row)
        return [out[k] for k in sorted(out)]

    pure_by_mass = best_by_mass(pure_unique)
    coupled_by_mass = best_by_mass(coupled_unique)
    pure_by_speed = best_by_speed(pure_unique)
    coupled_by_speed = best_by_speed(coupled_unique)

    in_domain_hit_records = [
        r
        for r in records
        if r["hit_window"]
        and not r["used_out_of_range_data"]
        and r["V_min_mps"] >= 10.0 - 1e-9
        and r["V_max_mps"] <= 25.0 + 1e-9
    ]
    in_domain_hit_records.sort(
        key=lambda r: (
            -r["T_plane_s"],
            abs(r["z_at_D_m"] - 1.0),
        )
    )

    traj_fields = [
        "V0_mps",
        "mass_g",
        "alpha_early_deg",
        "alpha_late_deg",
        "t_switch_s",
        "reached_plane",
        "hit_window",
        "z_at_D_m",
        "T_plane_s",
        "V_at_D_mps",
        "V_min_mps",
        "V_max_mps",
        "used_legacy_table",
        "used_out_of_range_data",
        "source_sequence",
    ]
    eng.write_csv(
        HERE / "模块2_全量轨迹.csv",
        traj_fields,
        [
            {
                "V0_mps": r["V0_mps"],
                "mass_g": r["mass_g"],
                "alpha_early_deg": r["alpha_early_deg"],
                "alpha_late_deg": r["alpha_late_deg"],
                "t_switch_s": r["t_switch_s"],
                "reached_plane": r["reached_plane"],
                "hit_window": r["hit_window"],
                "z_at_D_m": r["z_at_D_m"],
                "T_plane_s": r["T_plane_s"],
                "V_at_D_mps": r["V_at_D_mps"],
                "V_min_mps": r["V_min_mps"],
                "V_max_mps": r["V_max_mps"],
                "used_legacy_table": r["used_legacy_table"],
                "used_out_of_range_data": r[
                    "used_out_of_range_data"
                ],
                "source_sequence": r["source_sequence"],
            }
            for r in records
        ],
    )

    table_fields = [
        "初速度_mps",
        "质量_g",
        "重心_mm",
        "靶平面高度_m",
        "飞行时间_s",
        "到达速度_mps",
        "最低速度_mps",
        "最高速度_mps",
        "前段攻角_deg",
        "后段攻角_deg",
        "攻角切换时刻_s",
        "最高点_m",
        "是否命中靶窗",
        "是否使用旧表",
        "是否使用超出范围数据",
        "数据来源路径",
        "纯俯仰可配平",
        "允许偏航滚转耦合可配平",
        "纯俯仰可配平攻角下限_deg",
        "纯俯仰可配平攻角上限_deg",
        "纯俯仰攻角余量_deg",
        "耦合可配平攻角下限_deg",
        "耦合可配平攻角上限_deg",
        "耦合攻角余量_deg",
        "舵效锚点外推",
        "有效纯俯仰方案",
        "有效耦合方案",
        "候选分类",
    ]
    eng.write_csv(
        HERE / "模块2_扫参命中明细.csv", table_fields, hit_rows
    )
    matrix_fields = [
        "初速度_mps",
        "质量_g",
        "重心_mm",
        "是否到达靶平面",
        "靶平面高度_m",
        "飞行时间_s",
        "到达速度_mps",
        "最低速度_mps",
        "最高速度_mps",
        "前段攻角_deg",
        "后段攻角_deg",
        "攻角切换时刻_s",
        "最高点_m",
        "是否命中靶窗",
        "是否使用旧表",
        "是否使用超出范围数据",
        "数据来源路径",
        "纯俯仰可配平",
        "允许偏航滚转耦合可配平",
        "纯俯仰攻角余量_deg",
        "耦合攻角余量_deg",
        "结果分类",
    ]
    matrix_rows = summarize_matrix(records, cap, V_GRID, MASS_GRID)
    eng.write_csv(
        MODULE_DIR / "模块2_扫参总表.csv",
        matrix_fields,
        matrix_rows,
    )

    recommended = []
    seen = set()
    for tag, rows in (
        ("纯俯仰最长时间", pure_unique[:50]),
        ("耦合最长时间", coupled_unique[:50]),
        ("纯俯仰留0.1m余量", pure_robust[:50]),
        ("耦合留0.1m余量", coupled_robust[:50]),
        ("纯俯仰控制余量>=0.5度", pure_safe[:50]),
        ("耦合控制余量>=0.5度", coupled_safe[:50]),
        ("纯俯仰使用旧表", pure_old[:50]),
        ("耦合使用旧表", coupled_old[:50]),
        ("纯俯仰旧表稳妥", pure_old_safe[:50]),
        ("耦合旧表稳妥", coupled_old_safe[:50]),
    ):
        for row in rows:
            key = (tag,) + trajectory_key(row) + (row["重心_mm"],)
            if key in seen:
                continue
            seen.add(key)
            item = dict(row)
            item["推荐类别"] = tag
            recommended.append(item)
    eng.write_csv(
        HERE / "模块2_推荐候选.csv",
        ["推荐类别"] + table_fields,
        recommended,
    )

    trim_rows = []
    for x_com in CG_VALUES:
        item = cap["by_cg"][x_com]
        for mode in ("PURE_PITCH", "MAX_PITCH"):
            trim_rows.append(
                {
                    "重心_mm": round(x_com * 1000.0, 3),
                    "配平限制": mode,
                    "最大低头攻角_deg": item[mode]["alpha_min_deg"],
                    "最大抬头攻角_deg": item[mode]["alpha_max_deg"],
                    "最大抬头力矩系数": item[mode]["dCm_max"],
                    "最大低头力矩系数": item[mode]["dCm_min"],
                    "舵角限制_deg": 10.0,
                    "舵效参考": "V20_alpha0_beta0_anchor",
                }
            )
    eng.write_csv(
        HERE / "模块2_重心配平能力.csv",
        list(trim_rows[0].keys()),
        trim_rows,
    )

    def validate_candidate(row):
        if row is None:
            return None
        scalar = eng.integrate_trajectory(
            row["初速度_mps"],
            row["质量_g"] / 1000.0,
            row["前段攻角_deg"],
            row["后段攻角_deg"],
            row["攻角切换时刻_s"],
            aero,
        )
        return {
            "输入": {
                "V0_mps": row["初速度_mps"],
                "mass_g": row["质量_g"],
                "x_com_mm": row["重心_mm"],
                "alpha_early_deg": row["前段攻角_deg"],
                "alpha_late_deg": row["后段攻角_deg"],
                "t_switch_s": row["攻角切换时刻_s"],
            },
            "批量计算": row,
            "标量复算": {
                "z_at_D_m": scalar["z_at_D_m"],
                "T_plane_s": scalar["T_plane_s"],
                "V_min_mps": scalar["V_min_mps"],
                "used_legacy_table": scalar["used_legacy_table"],
                "used_out_of_range_data": scalar[
                    "used_out_of_range_data"
                ],
                "hit_window": scalar["hit_window"],
            },
            "差值": {
                "z_at_D_m": scalar["z_at_D_m"] - row["靶平面高度_m"],
                "T_plane_s": scalar["T_plane_s"] - row["飞行时间_s"],
                "V_min_mps": scalar["V_min_mps"] - row["最低速度_mps"],
            },
        }

    scalar_validation = {
        "best_pure_safe": validate_candidate(
            pure_safe[0] if pure_safe else None
        ),
        "best_coupled_safe": validate_candidate(
            coupled_safe[0] if coupled_safe else None
        ),
        "best_pure_with_old_table": validate_candidate(
            pure_old[0] if pure_old else None
        ),
        "best_coupled_with_old_table": validate_candidate(
            coupled_old[0] if coupled_old else None
        ),
    }
    with open(HERE / "模块2_标量复算验证.json", "w", encoding="utf-8") as f:
        json.dump(
            eng.clean_json(scalar_validation),
            f,
            ensure_ascii=False,
            indent=2,
        )

    summary = {
        "parameters": {
            "theta0_deg": eng.THETA0_DEG,
            "D_plane_m": eng.D_PLANE,
            "target_height_range_m": [0.8, 1.3],
            "V0_range_mps": [10.0, 25.0],
            "mass_range_kg": [eng.MASS_MIN_KG, eng.MASS_MAX_KG],
            "cg_range_m": [eng.CG_MIN_M, eng.CG_MAX_M],
            "coarse_grid": {
                "V0_mps": V_GRID,
                "mass_kg": MASS_GRID,
                "alpha_early_deg": AE_GRID,
                "alpha_late_deg": AL_GRID,
                "t_switch_s": TS_GRID,
            },
            "seam_grid": {
                "V0_mps": V_SEAM,
                "mass_kg": MASS_SEAM,
                "alpha_early_deg": AE_SEAM,
                "alpha_late_deg": AL_SEAM,
                "t_switch_s": TS_SEAM,
            },
            "refinement": (
                "Coordinate scan around top coarse seeds: dV=0.1 m/s, "
                "dm=1 g, dalpha=0.5 deg, dt_switch=0.05 s, two rounds"
            ),
            "blend_rule": (
                "V<=20 uses MAIN_935 (V10-20); V>20 uses corrected "
                "LEGACY_546 (V20-25)"
            ),
        },
        "counts": {
            "coarse_trajectories": len(coarse_records),
            "seam_trajectories": len(seam_records),
            "unique_trajectories": len(records),
            "trajectories_hit_window": sum(
                r["hit_window"] for r in records
            ),
            "candidate_rows_in_table": len(hit_rows),
            "valid_pure_trajectories": len(pure_unique),
            "valid_coupled_trajectories": len(coupled_unique),
            "in_domain_hit_trajectories_ignoring_trim": len(
                in_domain_hit_records
            ),
        },
        "diagnostics": {
            "max_T_all_hits_ignoring_trim_s": (
                in_domain_hit_records[0]["T_plane_s"]
                if in_domain_hit_records
                else None
            ),
            "max_T_pure_s": (
                pure_unique[0]["飞行时间_s"] if pure_unique else None
            ),
            "max_T_coupled_s": (
                coupled_unique[0]["飞行时间_s"]
                if coupled_unique
                else None
            ),
            "max_T_pure_safe_s": (
                pure_safe[0]["飞行时间_s"] if pure_safe else None
            ),
            "max_T_coupled_safe_s": (
                coupled_safe[0]["飞行时间_s"] if coupled_safe else None
            ),
            "count_reaching_2p4_ignoring_trim": sum(
                r["T_plane_s"] >= 2.4 for r in in_domain_hit_records
            ),
            "count_reaching_2p4_pure": sum(
                r["飞行时间_s"] >= 2.4 for r in pure_unique
            ),
            "count_reaching_2p4_coupled": sum(
                r["飞行时间_s"] >= 2.4 for r in coupled_unique
            ),
        },
        "trim_envelopes": trim_rows,
        "top_all_hits_ignoring_trim": eng.clean_json(
            in_domain_hit_records[:20]
        ),
        "best_pure": eng.clean_json(pure_unique[:20]),
        "best_coupled": eng.clean_json(coupled_unique[:20]),
        "best_pure_safe": eng.clean_json(pure_safe[:20]),
        "best_coupled_safe": eng.clean_json(coupled_safe[:20]),
        "best_pure_with_old_table": eng.clean_json(pure_old[:20]),
        "best_coupled_with_old_table": eng.clean_json(coupled_old[:20]),
        "best_pure_old_safe": eng.clean_json(pure_old_safe[:20]),
        "best_coupled_old_safe": eng.clean_json(coupled_old_safe[:20]),
        "best_pure_by_mass": eng.clean_json(pure_by_mass),
        "best_coupled_by_mass": eng.clean_json(coupled_by_mass),
        "best_pure_by_speed": eng.clean_json(pure_by_speed),
        "best_coupled_by_speed": eng.clean_json(coupled_by_speed),
        "scalar_validation": eng.clean_json(scalar_validation),
    }
    with open(HERE / "模块2_摘要.json", "w", encoding="utf-8") as f:
        json.dump(eng.clean_json(summary), f, ensure_ascii=False, indent=2)

    print(json.dumps(eng.clean_json(summary["counts"]), ensure_ascii=False, indent=2))
    print(json.dumps(eng.clean_json(summary["diagnostics"]), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
