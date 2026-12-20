#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Plot the no-trim diagnostic trajectory against the current safe trajectory."""

from __future__ import annotations

import os
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
os.environ.setdefault("MPLCONFIGDIR", "/tmp/dart_licheerv_mplconfig")
sys.path.insert(0, str(HERE))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import aero_engine as eng


CASES = (
    {
        "name": "理想诊断（无配平限制）",
        "short": "理想诊断",
        "V0": 17.0,
        "mass": 0.1933,
        "alpha_early": 15.0,
        "alpha_late": -30.0,
        "t_switch": 1.6,
        "color": "#d62728",
        "linestyle": "--",
    },
    {
        "name": "当前稳妥纯俯仰",
        "short": "当前稳妥",
        "V0": 17.0,
        "mass": 0.1653,
        "alpha_early": 5.0,
        "alpha_late": -10.0,
        "t_switch": 1.1,
        "color": "#1f77b4",
        "linestyle": "-",
    },
)


def run_case(case, aero):
    result = eng.integrate_trajectory(
        case["V0"],
        case["mass"],
        case["alpha_early"],
        case["alpha_late"],
        case["t_switch"],
        aero,
    )
    return result


def main():
    main_table = eng.Table(eng.MAIN_CSV)
    main_slice = eng.build_slice(main_table, 0.0)
    aero = eng.HybridAero(main_slice, main_slice)
    results = [run_case(case, aero) for case in CASES]

    ideal, safe = results
    assert abs(ideal["T_plane_s"] - 2.4401050891563485) < 1e-4
    assert abs(safe["T_plane_s"] - 2.113788586446696) < 1e-4

    plt.rcParams["font.family"] = "Noto Sans CJK JP"
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(12.4, 6.8), dpi=180)
    fig.subplots_adjust(left=0.07, right=0.985, top=0.88, bottom=0.20)
    ax.set_aspect("equal", adjustable="box")

    z_top = 8.0
    ax.plot(
        [eng.D_PLANE, eng.D_PLANE],
        [0.0, z_top],
        color="#555555",
        linewidth=1.2,
        linestyle=":",
        label="靶平面",
        zorder=1,
    )
    ax.plot(
        [eng.D_PLANE, eng.D_PLANE],
        [0.8, 1.3],
        color="#2ca02c",
        linewidth=7.0,
        solid_capstyle="round",
        label="靶窗 0.8–1.3 m",
        zorder=2,
    )

    for case, result in zip(CASES, results):
        states = result["states"]
        times = result["times"]
        x_values = states[:, 0]
        z_values = states[:, 1]
        ax.plot(
            x_values,
            z_values,
            color=case["color"],
            linewidth=2.4,
            linestyle=case["linestyle"],
            label=case["name"],
            zorder=4,
        )

        launch = states[0]
        ax.scatter(
            [launch[0]],
            [launch[1]],
            color=case["color"],
            edgecolor="white",
            linewidth=0.8,
            s=46,
            zorder=6,
        )

        switch_index = int(np.argmin(np.abs(times - case["t_switch"])))
        ax.scatter(
            [states[switch_index, 0]],
            [states[switch_index, 1]],
            marker="s",
            color=case["color"],
            edgecolor="white",
            linewidth=0.8,
            s=54,
            zorder=6,
        )

        apex_index = int(np.argmax(z_values))
        ax.scatter(
            [x_values[apex_index]],
            [z_values[apex_index]],
            marker="^",
            color=case["color"],
            edgecolor="white",
            linewidth=0.8,
            s=64,
            zorder=6,
        )
        ax.annotate(
            f"最高点 z={z_values[apex_index]:.2f} m",
            xy=(x_values[apex_index], z_values[apex_index]),
            xytext=(0, 9 if case["alpha_late"] == -30.0 else -18),
            textcoords="offset points",
            ha="center",
            fontsize=8.5,
            color=case["color"],
        )

        ax.scatter(
            [x_values[-1]],
            [z_values[-1]],
            marker="o",
            color=case["color"],
            edgecolor="white",
            linewidth=0.8,
            s=60,
            zorder=6,
        )
        impact_label_y = (
            3.15 if case["alpha_late"] == -30.0 else 1.55
        )
        ax.annotate(
            f"T={result['T_plane_s']:.3f} s\nz={result['z_at_D_m']:.3f} m",
            xy=(x_values[-1], z_values[-1]),
            xytext=(20.9, impact_label_y),
            textcoords="data",
            ha="right",
            fontsize=8.5,
            color=case["color"],
            arrowprops={
                "arrowstyle": "-",
                "color": case["color"],
                "linewidth": 0.8,
            },
        )

    ax.set_xlim(-0.7, eng.D_PLANE + 1.2)
    ax.set_ylim(-0.2, z_top)
    ax.set_xlabel("水平距离 x (m)")
    ax.set_ylabel("高度 z (m)")
    ax.set_title(
        "固定发射角 36.1°：无配平限制理想轨迹与当前可执行稳妥轨迹",
        fontsize=14,
        pad=12,
    )
    ax.grid(True, color="#d9d9d9", linewidth=0.6, alpha=0.8)
    ax.legend(loc="upper left", frameon=True, fontsize=9)

    info = (
        "理想诊断：V0=17.0 m/s，质量=193.3 g，"
        "攻角 +15° → -30°（1.6 s 切换），需要不可实现的 -30°\n"
        "当前稳妥：V0=17.0 m/s，质量=165.3 g，重心 +37 mm，"
        "攻角 +5° → -10°（1.1 s 切换）"
    )
    fig.text(
        0.5,
        0.045,
        info,
        ha="center",
        va="center",
        fontsize=8.5,
        bbox={
            "boxstyle": "round,pad=0.45",
            "facecolor": "white",
            "edgecolor": "#bcbcbc",
            "alpha": 0.94,
        },
    )

    output = HERE / "模块2_理想轨迹对比_2D.png"
    fig.savefig(output, dpi=180)
    plt.close(fig)
    print(output)


if __name__ == "__main__":
    main()
