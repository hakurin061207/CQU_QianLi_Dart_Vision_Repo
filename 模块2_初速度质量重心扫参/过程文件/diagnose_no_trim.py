#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnostic only: full table alpha range, no CG trim limit."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import aero_engine as eng


HERE = Path(__file__).resolve().parent


def main():
    main_table = eng.Table(eng.MAIN_CSV)
    main_slice = eng.build_slice(main_table, 0.0)
    # V<=20 always stays in the main table after launch.
    aero = eng.HybridAero(main_slice, main_slice)

    V_GRID = [16.0, 17.0, 18.0, 19.0, 20.0]
    MASS_GRID = [round(0.1633 + 0.005 * i, 4) for i in range(9)]
    ALPHA_GRID = [float(a) for a in range(-30, 31, 5)]
    TS_GRID = [0.3, 0.7, 1.1, 1.6, 2.2]
    V0g, massg, aeg, alg, tsg = np.meshgrid(
        V_GRID, MASS_GRID, ALPHA_GRID, ALPHA_GRID, TS_GRID, indexing="ij"
    )
    batch = eng.simulate_batch(
        V0g.ravel(),
        massg.ravel(),
        aeg.ravel(),
        alg.ravel(),
        tsg.ravel(),
        aero,
    )
    hit = (
        batch["hit_window"]
        & (~batch["used_out_of_range_data"])
        & (batch["V_min_mps"] >= 10.0 - 1e-9)
        & (batch["V_max_mps"] <= 20.0 + 1e-9)
    )
    idx = np.where(hit)[0]
    idx = idx[np.argsort(-batch["T_plane_s"][idx])]
    top = []
    for i in idx[:30]:
        top.append(
            {
                "V0_mps": float(V0g.ravel()[i]),
                "mass_g": round(float(massg.ravel()[i]) * 1000.0, 1),
                "alpha_early_deg": float(aeg.ravel()[i]),
                "alpha_late_deg": float(alg.ravel()[i]),
                "t_switch_s": float(tsg.ravel()[i]),
                "T_plane_s": float(batch["T_plane_s"][i]),
                "z_at_D_m": float(batch["z_at_D_m"][i]),
                "V_at_D_mps": float(batch["V_at_D_mps"][i]),
                "V_min_mps": float(batch["V_min_mps"][i]),
                "z_max_m": float(batch["z_max_m"][i]),
                "used_out_of_range_data": bool(
                    batch["used_out_of_range_data"][i]
                ),
            }
        )
    out = {
        "description": (
            "Diagnostic only: V=16..20, alpha in [-30,30], no CG/trim check"
        ),
        "count": int(len(idx)),
        "count_T_ge_2_4": int(
            np.sum(batch["T_plane_s"][idx] >= 2.4)
        ),
        "max_T_s": (
            float(batch["T_plane_s"][idx[0]]) if len(idx) else None
        ),
        "top": top,
    }
    with open(HERE / "模块2_无配平限制诊断.json", "w", encoding="utf-8") as f:
        json.dump(eng.clean_json(out), f, ensure_ascii=False, indent=2)
    print(
        json.dumps(
            {
                "count": out["count"],
                "count_T_ge_2_4": out["count_T_ge_2_4"],
                "max_T_s": out["max_T_s"],
                "best": top[0] if top else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
