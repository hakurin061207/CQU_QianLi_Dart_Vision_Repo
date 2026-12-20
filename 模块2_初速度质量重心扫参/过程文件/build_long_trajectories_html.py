#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a self-contained interactive HTML plot for long-duration trajectories."""

from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import aero_engine as eng


MIN_TIME_S = 2.0
MAX_POINTS_PER_CURVE = 100


def as_bool(value):
    return str(value).strip().lower() == "true"


def trajectory_key(record):
    return (
        round(float(record["V0_mps"]), 4),
        round(float(record["mass_g"]), 2),
        round(float(record["alpha_early_deg"]), 3),
        round(float(record["alpha_late_deg"]), 3),
        round(float(record["t_switch_s"]), 4),
    )


def required_alphas(early_deg, late_deg):
    low = min(0.0, early_deg, late_deg)
    high = max(0.0, early_deg, late_deg)
    values = np.arange(low, high + 1e-9, 0.5)
    return sorted(
        set([0.0, early_deg, late_deg] + [float(value) for value in values])
    )


def sorted_numbers(values):
    return [float(value) for value in sorted(set(values))]


def load_official_long_curves():
    path = HERE / "模块2_扫参命中明细.csv"
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    grouped = {}
    for row in rows:
        if not as_bool(row["是否命中靶窗"]):
            continue
        if as_bool(row["是否使用超出范围数据"]):
            continue
        if float(row["最低速度_mps"]) < 10.0 - 1e-9:
            continue
        if float(row["最高速度_mps"]) > 25.0 + 1e-9:
            continue
        if float(row["飞行时间_s"]) < MIN_TIME_S - 1e-9:
            continue
        key = trajectory_key(
            {
                "V0_mps": row["初速度_mps"],
                "mass_g": row["质量_g"],
                "alpha_early_deg": row["前段攻角_deg"],
                "alpha_late_deg": row["后段攻角_deg"],
                "t_switch_s": row["攻角切换时刻_s"],
            }
        )
        grouped.setdefault(key, []).append(row)

    curves = {}
    for key, group in grouped.items():
        pure_rows = [
            row for row in group if as_bool(row["有效纯俯仰方案"])
        ]
        coupled_rows = [
            row for row in group if as_bool(row["允许偏航滚转耦合可配平"])
        ]
        if pure_rows:
            best = max(
                pure_rows,
                key=lambda row: float(row["纯俯仰攻角余量_deg"]),
            )
            status = "pure"
        elif coupled_rows:
            best = max(
                coupled_rows,
                key=lambda row: float(row["耦合攻角余量_deg"]),
            )
            status = "coupled"
        else:
            best = max(
                group,
                key=lambda row: float(row["耦合攻角余量_deg"]),
            )
            status = "none"

        curves[key] = {
            "key": key,
            "id": None,
            "official": True,
            "diagnostic": False,
            "official_status": status,
            "diagnostic_only": False,
            "V0_mps": float(best["初速度_mps"]),
            "mass_g": float(best["质量_g"]),
            "alpha_early_deg": float(best["前段攻角_deg"]),
            "alpha_late_deg": float(best["后段攻角_deg"]),
            "t_switch_s": float(best["攻角切换时刻_s"]),
            "T_plane_s": float(best["飞行时间_s"]),
            "z_at_D_m": float(best["靶平面高度_m"]),
            "z_max_m": float(best["最高点_m"]),
            "V_at_D_mps": float(best["到达速度_mps"]),
            "V_min_mps": float(best["最低速度_mps"]),
            "used_legacy_table": as_bool(best["是否使用旧表"]),
            "source_sequence": best["数据来源路径"],
            "pure_cgs_mm": sorted_numbers(
                float(row["重心_mm"]) for row in pure_rows
            ),
            "coupled_cgs_mm": sorted_numbers(
                float(row["重心_mm"]) for row in coupled_rows
            ),
            "best_cg_mm": float(best["重心_mm"]),
            "best_pure_margin_deg": (
                float(best["纯俯仰攻角余量_deg"])
                if pure_rows
                else None
            ),
            "best_coupled_margin_deg": float(
                best["耦合攻角余量_deg"]
            ),
        }
    return curves


def merge_diagnostic_top(curves, trim_capability):
    path = HERE / "模块2_无配平限制诊断.json"
    with path.open(encoding="utf-8") as handle:
        top_rows = json.load(handle)["top"]

    for row in top_rows:
        key = trajectory_key(row)
        if key in curves:
            curves[key]["diagnostic"] = True
            continue

        alphas = required_alphas(
            float(row["alpha_early_deg"]),
            float(row["alpha_late_deg"]),
        )
        pure_cgs = []
        coupled_cgs = []
        margins = []
        for cg_m, item in trim_capability["by_cg"].items():
            cg_mm = round(cg_m * 1000.0, 3)
            pure_ok = eng.trim_alphas_feasible(
                item, "PURE_PITCH", alphas
            )
            coupled_ok = eng.trim_alphas_feasible(
                item, "MAX_PITCH", alphas
            )
            pure_margin = eng.trim_margin_deg(
                item, "PURE_PITCH", alphas
            )
            coupled_margin = eng.trim_margin_deg(
                item, "MAX_PITCH", alphas
            )
            if pure_ok:
                pure_cgs.append(cg_mm)
            if coupled_ok:
                coupled_cgs.append(cg_mm)
            margins.append((coupled_margin, cg_mm))

        if pure_cgs:
            status = "pure"
            best_cg = pure_cgs[0]
        elif coupled_cgs:
            status = "coupled"
            best_cg = coupled_cgs[0]
        else:
            status = "none"
            best_cg = max(margins)[1]

        curves[key] = {
            "key": key,
            "id": None,
            "official": False,
            "diagnostic": True,
            "official_status": status,
            "diagnostic_only": True,
            "V0_mps": float(row["V0_mps"]),
            "mass_g": float(row["mass_g"]),
            "alpha_early_deg": float(row["alpha_early_deg"]),
            "alpha_late_deg": float(row["alpha_late_deg"]),
            "t_switch_s": float(row["t_switch_s"]),
            "T_plane_s": float(row["T_plane_s"]),
            "z_at_D_m": float(row["z_at_D_m"]),
            "z_max_m": float(row["z_max_m"]),
            "V_at_D_mps": float(row["V_at_D_mps"]),
            "V_min_mps": float(row["V_min_mps"]),
            "used_legacy_table": False,
            "source_sequence": "DIAGNOSTIC_NO_TRIM",
            "pure_cgs_mm": sorted_numbers(pure_cgs),
            "coupled_cgs_mm": sorted_numbers(coupled_cgs),
            "best_cg_mm": best_cg if (pure_cgs or coupled_cgs) else None,
            "best_pure_margin_deg": None,
            "best_coupled_margin_deg": None,
        }


def downsample(states, times, t_switch):
    count = len(states)
    if count <= MAX_POINTS_PER_CURVE:
        indices = np.arange(count)
    else:
        indices = set(
            int(round(value))
            for value in np.linspace(0, count - 1, MAX_POINTS_PER_CURVE)
        )
        indices.add(int(np.argmax(states[:, 1])))
        indices.add(int(np.argmin(np.abs(times - t_switch))))
        indices.add(count - 1)
        indices = np.asarray(sorted(indices), dtype=int)
    points = states[indices][:, [0, 1]]
    return [
        [round(float(x), 4), round(float(z), 4)]
        for x, z in points
    ]


def attach_geometry(curves):
    main_table = eng.Table(eng.MAIN_CSV)
    legacy_table = eng.Table(eng.LEGACY_CSV)
    main_slice = eng.build_slice(main_table, 0.0)
    legacy_slice = eng.build_slice(legacy_table, 0.0)
    aero = eng.HybridAero(main_slice, legacy_slice)

    ordered = sorted(
        curves.values(),
        key=lambda item: (
            -item["T_plane_s"],
            item["V0_mps"],
            item["mass_g"],
            item["alpha_late_deg"],
        ),
    )
    for index, curve in enumerate(ordered, start=1):
        curve["id"] = f"C{index:04d}"
        result = eng.integrate_trajectory(
            curve["V0_mps"],
            curve["mass_g"] / 1000.0,
            curve["alpha_early_deg"],
            curve["alpha_late_deg"],
            curve["t_switch_s"],
            aero,
        )
        if abs(result["T_plane_s"] - curve["T_plane_s"]) > 2e-3:
            raise ValueError(
                f"Trajectory time mismatch: {curve['id']} "
                f"{result['T_plane_s']} vs {curve['T_plane_s']}"
            )
        if abs(result["z_max_m"] - curve["z_max_m"]) > 5e-3:
            raise ValueError(
                f"Trajectory height mismatch: {curve['id']} "
                f"{result['z_max_m']} vs {curve['z_max_m']}"
            )
        curve["T_plane_s"] = float(result["T_plane_s"])
        curve["z_at_D_m"] = float(result["z_at_D_m"])
        curve["z_max_m"] = float(result["z_max_m"])
        curve["V_at_D_mps"] = float(result["V_at_D_mps"])
        curve["V_min_mps"] = float(result["V_min_mps"])
        curve["points"] = downsample(
            result["states"], result["times"], curve["t_switch_s"]
        )
    return ordered


def category_for(curve):
    if curve["diagnostic_only"]:
        return "ideal"
    return curve["official_status"]


def build_payload():
    main_table = eng.Table(eng.MAIN_CSV)
    trim_capability = eng.build_trim_capability(main_table)
    curves = load_official_long_curves()
    official_count = len(curves)
    merge_diagnostic_top(curves, trim_capability)
    diagnostic_only_count = sum(
        curve["diagnostic_only"] for curve in curves.values()
    )
    ordered = attach_geometry(curves)

    payload = []
    for curve in ordered:
        pure_cgs = curve["pure_cgs_mm"]
        coupled_cgs = curve["coupled_cgs_mm"]
        if curve["diagnostic_only"]:
            category = "ideal"
        else:
            category = curve["official_status"]
        payload.append(
            {
                "id": curve["id"],
                "category": category,
                "official": curve["official"],
                "diagnostic": curve["diagnostic"],
                "diagnosticOnly": curve["diagnostic_only"],
                "T": round(curve["T_plane_s"], 6),
                "V0": round(curve["V0_mps"], 4),
                "mass": round(curve["mass_g"], 1),
                "alphaEarly": round(curve["alpha_early_deg"], 3),
                "alphaLate": round(curve["alpha_late_deg"], 3),
                "switchTime": round(curve["t_switch_s"], 4),
                "apex": round(curve["z_max_m"], 6),
                "targetZ": round(curve["z_at_D_m"], 6),
                "arrivalV": round(curve["V_at_D_mps"], 6),
                "minV": round(curve["V_min_mps"], 6),
                "legacy": curve["used_legacy_table"],
                "source": curve["source_sequence"],
                "pureCgs": [round(value, 3) for value in pure_cgs],
                "coupledCgs": [round(value, 3) for value in coupled_cgs],
                "bestCg": (
                    round(curve["best_cg_mm"], 3)
                    if curve["best_cg_mm"] is not None
                    else None
                ),
                "pureMargin": (
                    round(curve["best_pure_margin_deg"], 4)
                    if curve["best_pure_margin_deg"] is not None
                    else None
                ),
                "coupledMargin": (
                    round(curve["best_coupled_margin_deg"], 4)
                    if curve["best_coupled_margin_deg"] is not None
                    else None
                ),
                "points": curve["points"],
            }
        )
    return {
        "curves": payload,
        "stats": {
            "total": len(payload),
            "official": official_count,
            "diagnosticOnly": diagnostic_only_count,
            "minTime": MIN_TIME_S,
        },
    }


def render_html(payload):
    data_json = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    )
    return HTML_TEMPLATE.replace("__DATA__", data_json)


HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>长时长轨迹交互图</title>
  <style>
    :root {
      --bg: #f3f5f8;
      --panel: #ffffff;
      --ink: #1d2733;
      --muted: #667085;
      --line: #d8dee7;
      --grid: #e8edf3;
      --pure: #1f77b4;
      --coupled: #dd6b20;
      --none: #8b95a5;
      --ideal: #d62728;
      --target: #2a9d5b;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI",
        "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
    }
    .page {
      max-width: 1660px;
      margin: 0 auto;
      padding: 18px;
    }
    .topbar {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 20px;
      margin-bottom: 14px;
    }
    h1 {
      margin: 0 0 6px;
      font-size: 24px;
      letter-spacing: .01em;
    }
    .subtitle {
      margin: 0;
      max-width: 980px;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.55;
    }
    .summary {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      justify-content: flex-end;
    }
    .chip {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 6px 11px;
      font-size: 12px;
      white-space: nowrap;
    }
    .layout {
      display: grid;
      grid-template-columns: 390px minmax(0, 1fr);
      gap: 14px;
      align-items: start;
    }
    .panel {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 14px;
      box-shadow: 0 3px 14px rgba(23, 35, 52, .05);
    }
    .sidebar {
      position: sticky;
      top: 14px;
      height: calc(100vh - 28px);
      min-height: 650px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .controls {
      padding: 14px;
      border-bottom: 1px solid var(--line);
    }
    .control-row {
      display: flex;
      align-items: center;
      gap: 9px;
      margin-bottom: 9px;
    }
    .control-row:last-child { margin-bottom: 0; }
    .control-row label {
      color: var(--muted);
      font-size: 12px;
      white-space: nowrap;
    }
    input[type="range"] { flex: 1; accent-color: var(--pure); }
    input[type="search"], select {
      flex: 1;
      min-width: 0;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 7px 9px;
      background: #fff;
      color: var(--ink);
      font: inherit;
      font-size: 12px;
    }
    .buttons {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 7px;
      margin-top: 10px;
    }
    button {
      border: 1px solid var(--line);
      background: #fff;
      color: var(--ink);
      border-radius: 8px;
      padding: 7px 8px;
      cursor: pointer;
      font: inherit;
      font-size: 12px;
    }
    button:hover { background: #f1f5fa; }
    .list-meta {
      padding: 9px 14px;
      color: var(--muted);
      font-size: 12px;
      border-bottom: 1px solid var(--line);
      display: flex;
      justify-content: space-between;
    }
    .list {
      overflow: auto;
      flex: 1;
      padding: 6px;
    }
    .row {
      display: grid;
      grid-template-columns: 23px 8px minmax(0, 1fr) auto;
      gap: 8px;
      align-items: center;
      padding: 8px 8px;
      border-radius: 9px;
      cursor: pointer;
      border: 1px solid transparent;
      margin-bottom: 3px;
    }
    .row:hover { background: #f5f8fc; }
    .row.selected {
      background: #eef6ff;
      border-color: #9dc6ef;
    }
    .row.hidden-row { opacity: .48; }
    .row input { accent-color: var(--pure); }
    .swatch {
      width: 7px;
      height: 30px;
      border-radius: 5px;
      background: var(--none);
    }
    .row-title {
      font-size: 12px;
      font-weight: 650;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .row-sub {
      margin-top: 2px;
      color: var(--muted);
      font-size: 10.5px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .time-tag {
      font-variant-numeric: tabular-nums;
      font-size: 12px;
      font-weight: 700;
    }
    .main {
      display: grid;
      gap: 14px;
      min-width: 0;
    }
    .chart-card { padding: 13px 14px 8px; }
    .chart-head {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: center;
      margin-bottom: 4px;
    }
    .chart-title {
      font-size: 15px;
      font-weight: 700;
    }
    .legend {
      display: flex;
      flex-wrap: wrap;
      gap: 11px;
      color: var(--muted);
      font-size: 11px;
    }
    .legend span {
      display: inline-flex;
      gap: 5px;
      align-items: center;
    }
    .legend i {
      width: 18px;
      height: 3px;
      display: inline-block;
      border-radius: 3px;
    }
    #chart {
      width: 100%;
      height: auto;
      display: block;
      user-select: none;
    }
    .axis-label { fill: #566171; font-size: 12px; }
    .tick-label { fill: #667085; font-size: 11px; }
    .grid-line { stroke: var(--grid); stroke-width: 1; }
    .axis-line { stroke: #697586; stroke-width: 1.2; }
    .curve {
      fill: none;
      stroke-linecap: round;
      stroke-linejoin: round;
      pointer-events: stroke;
      cursor: pointer;
      vector-effect: non-scaling-stroke;
      transition: opacity .12s ease;
    }
    .curve:hover { opacity: 1 !important; }
    .selected-outline {
      fill: none;
      stroke: #111827;
      stroke-width: 6;
      stroke-linecap: round;
      stroke-linejoin: round;
      opacity: .25;
      pointer-events: none;
      vector-effect: non-scaling-stroke;
    }
    .selected-line {
      fill: none;
      stroke-width: 3.6;
      stroke-linecap: round;
      stroke-linejoin: round;
      pointer-events: none;
      vector-effect: non-scaling-stroke;
    }
    .detail-card { padding: 14px; }
    .detail-top {
      display: flex;
      align-items: center;
      gap: 9px;
      margin-bottom: 10px;
    }
    .detail-id {
      font-weight: 800;
      font-size: 14px;
    }
    .badge {
      border-radius: 999px;
      padding: 4px 9px;
      font-size: 11px;
      color: #fff;
      background: var(--none);
    }
    .metrics {
      display: grid;
      grid-template-columns: repeat(6, minmax(120px, 1fr));
      gap: 9px;
    }
    .metric {
      border: 1px solid var(--line);
      background: #fbfcfe;
      border-radius: 10px;
      padding: 10px;
      min-height: 70px;
    }
    .metric .label {
      color: var(--muted);
      font-size: 11px;
      margin-bottom: 5px;
    }
    .metric .value {
      font-size: 17px;
      font-weight: 760;
      font-variant-numeric: tabular-nums;
    }
    .metric .value.small {
      font-size: 13px;
      line-height: 1.25;
    }
    .detail-grid {
      display: grid;
      grid-template-columns: 1.1fr 1fr;
      gap: 10px;
      margin-top: 10px;
      font-size: 12px;
    }
    .kv {
      border: 1px solid var(--line);
      border-radius: 10px;
      overflow: hidden;
    }
    .kv-row {
      display: grid;
      grid-template-columns: 150px minmax(0, 1fr);
      border-bottom: 1px solid #edf0f4;
    }
    .kv-row:last-child { border-bottom: 0; }
    .kv-row .k {
      padding: 7px 9px;
      color: var(--muted);
      background: #f8fafc;
    }
    .kv-row .v {
      padding: 7px 9px;
      overflow-wrap: anywhere;
    }
    .note {
      margin-top: 10px;
      color: var(--muted);
      font-size: 11.5px;
      line-height: 1.55;
    }
    #tooltip {
      position: fixed;
      display: none;
      pointer-events: none;
      z-index: 50;
      max-width: 310px;
      padding: 9px 10px;
      background: rgba(20, 29, 40, .94);
      color: white;
      border-radius: 8px;
      font-size: 11.5px;
      line-height: 1.45;
      box-shadow: 0 6px 20px rgba(0,0,0,.22);
    }
    @media (max-width: 1180px) {
      .layout { grid-template-columns: 340px minmax(0, 1fr); }
      .metrics { grid-template-columns: repeat(3, 1fr); }
      .detail-grid { grid-template-columns: 1fr; }
    }
    @media (max-width: 820px) {
      .topbar { flex-direction: column; }
      .layout { grid-template-columns: 1fr; }
      .sidebar { position: static; height: 560px; }
      .metrics { grid-template-columns: repeat(2, 1fr); }
    }
  </style>
</head>
<body>
<div class="page">
  <div class="topbar">
    <div>
      <h1>长时长轨迹交互图</h1>
      <p class="subtitle" id="subtitle"></p>
    </div>
    <div class="summary">
      <div class="chip" id="summary-total"></div>
      <div class="chip" id="summary-shown"></div>
      <div class="chip">点击曲线或列表查看数据</div>
    </div>
  </div>

  <div class="layout">
    <aside class="panel sidebar">
      <div class="controls">
        <div class="control-row">
          <label for="minTime">最短时长</label>
          <input id="minTime" type="range" min="2.00" max="2.45" step="0.01" value="2.00">
          <strong id="minTimeValue" style="font-size:12px;width:44px;text-align:right">2.00 s</strong>
        </div>
        <div class="control-row">
          <label for="category">类型</label>
          <select id="category">
            <option value="all">全部曲线</option>
            <option value="pure">纯俯仰可配平</option>
            <option value="coupled">仅耦合可配平</option>
            <option value="none">37–45 mm 不可配平</option>
            <option value="ideal">无配平限制诊断</option>
          </select>
        </div>
        <div class="control-row">
          <label for="search">搜索</label>
          <input id="search" type="search" placeholder="速度 / 质量 / 攻角 / 重心">
        </div>
        <div class="buttons">
          <button id="showFiltered">显示当前筛选</button>
          <button id="hideFiltered">隐藏当前筛选</button>
          <button id="hideSelected">隐藏选中曲线</button>
          <button id="showAll">解除全部隐藏</button>
        </div>
      </div>
      <div class="list-meta">
        <span id="listCount"></span>
        <span>按飞行时间从长到短</span>
      </div>
      <div class="list" id="list"></div>
    </aside>

    <main class="main">
      <section class="panel chart-card">
        <div class="chart-head">
          <div class="chart-title">固定发射角 36.1°，水平距离与高度</div>
          <div class="legend">
            <span><i style="background:var(--pure)"></i>纯俯仰可配平</span>
            <span><i style="background:var(--coupled)"></i>仅耦合可配平</span>
            <span><i style="background:var(--none)"></i>37–45 mm 不可配平</span>
            <span><i style="background:var(--ideal)"></i>理想诊断</span>
            <span><i style="background:var(--target)"></i>靶窗</span>
          </div>
        </div>
        <svg id="chart" viewBox="0 0 1040 610" role="img" aria-label="长时长轨迹二维图"></svg>
      </section>

      <section class="panel detail-card" id="detail"></section>
    </main>
  </div>
</div>
<div id="tooltip"></div>

<script>
const DATA = __DATA__;
const curves = DATA.curves;
const stats = DATA.stats;
const byId = new Map(curves.map(c => [c.id, c]));
let selectedId = curves.length ? curves[0].id : null;
let minTime = stats.minTime;
let category = "all";
let searchText = "";

const colorMap = {
  pure: "#1f77b4",
  coupled: "#dd6b20",
  none: "#8b95a5",
  ideal: "#d62728"
};
const labelMap = {
  pure: "纯俯仰可配平",
  coupled: "仅允许偏航滚转耦合",
  none: "37–45 mm 重心下不可配平",
  ideal: "无配平限制诊断"
};
const margin = { left: 72, right: 28, top: 36, bottom: 58 };
const width = 1040, height = 610;
const plotW = width - margin.left - margin.right;
const plotH = height - margin.top - margin.bottom;
const xMax = 25.6;
const zMax = Math.max(8, Math.ceil(Math.max(...curves.map(c => c.apex)) + 0.35));
const SVG_NS = "http://www.w3.org/2000/svg";
const chart = document.getElementById("chart");
const listEl = document.getElementById("list");
const detailEl = document.getElementById("detail");
const tooltip = document.getElementById("tooltip");

function sx(x) { return margin.left + x / xMax * plotW; }
function sy(z) { return margin.top + (1 - z / zMax) * plotH; }
function svgEl(name, attrs = {}) {
  const el = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  return el;
}
function fmt(value, digits = 3) {
  return Number(value).toFixed(digits);
}
function cgText(cg) {
  if (cg === null || cg === undefined) return "无";
  const sign = cg >= 0 ? "+" : "";
  return `${sign}${fmt(cg, 1)} mm`;
}
function curveColor(curve) { return colorMap[curve.category] || colorMap.none; }
function pathData(points) {
  return points.map((p, i) =>
    `${i === 0 ? "M" : "L"}${fmt(sx(p[0]), 2)},${fmt(sy(p[1]), 2)}`
  ).join(" ");
}
function matches(curve) {
  if (curve.T + 1e-9 < minTime) return false;
  if (category === "ideal") {
    if (!curve.diagnostic) return false;
  } else if (category !== "all" && curve.category !== category) {
    return false;
  }
  if (searchText) {
    const cgValues = [...curve.pureCgs, ...curve.coupledCgs].join(",");
    const target = [
      curve.id, curve.V0, curve.mass, curve.alphaEarly, curve.alphaLate,
      curve.bestCg, cgValues, labelMap[curve.category]
    ].join(" ").toLowerCase();
    if (!target.includes(searchText.toLowerCase())) return false;
  }
  return true;
}
function cgDisplay(curve) {
  if (curve.diagnosticOnly) return "无（诊断）";
  if (curve.category === "pure") return `+${fmt(curve.bestCg, 1)} mm`;
  if (curve.category === "coupled") return `+${fmt(curve.bestCg, 1)} mm`;
  if (curve.bestCg !== null) return `无；最近 ${cgText(curve.bestCg)}`;
  return "无";
}
function cgList(values) {
  if (!values || !values.length) return "无";
  return values.map(v => cgText(v)).join("、");
}

function drawBase() {
  chart.innerHTML = "";
  const defs = svgEl("defs");
  const clip = svgEl("clipPath", { id: "plotClip" });
  clip.appendChild(svgEl("rect", {
    x: margin.left, y: margin.top, width: plotW, height: plotH
  }));
  defs.appendChild(clip);
  chart.appendChild(defs);

  for (let x = 0; x <= 25; x += 5) {
    const px = sx(x);
    chart.appendChild(svgEl("line", {
      x1: px, y1: margin.top, x2: px, y2: margin.top + plotH,
      class: "grid-line"
    }));
    const text = svgEl("text", {
      x: px, y: margin.top + plotH + 19,
      "text-anchor": "middle", class: "tick-label"
    });
    text.textContent = x;
    chart.appendChild(text);
  }
  for (let z = 0; z <= zMax; z += 1) {
    const py = sy(z);
    chart.appendChild(svgEl("line", {
      x1: margin.left, y1: py, x2: margin.left + plotW, y2: py,
      class: "grid-line"
    }));
    const text = svgEl("text", {
      x: margin.left - 11, y: py + 4,
      "text-anchor": "end", class: "tick-label"
    });
    text.textContent = z;
    chart.appendChild(text);
  }
  chart.appendChild(svgEl("line", {
    x1: margin.left, y1: margin.top + plotH,
    x2: margin.left + plotW, y2: margin.top + plotH,
    class: "axis-line"
  }));
  chart.appendChild(svgEl("line", {
    x1: margin.left, y1: margin.top,
    x2: margin.left, y2: margin.top + plotH,
    class: "axis-line"
  }));

  const xLabel = svgEl("text", {
    x: margin.left + plotW / 2, y: height - 14,
    "text-anchor": "middle", class: "axis-label"
  });
  xLabel.textContent = "水平距离 x (m)";
  chart.appendChild(xLabel);
  const yLabel = svgEl("text", {
    x: 18, y: margin.top + plotH / 2,
    transform: `rotate(-90 18 ${margin.top + plotH / 2})`,
    "text-anchor": "middle", class: "axis-label"
  });
  yLabel.textContent = "高度 z (m)";
  chart.appendChild(yLabel);

  const targetX = sx(25.23);
  chart.appendChild(svgEl("line", {
    x1: targetX, y1: sy(0), x2: targetX, y2: sy(zMax),
    stroke: "#6b7280", "stroke-width": 1.2,
    "stroke-dasharray": "4 5"
  }));
  chart.appendChild(svgEl("line", {
    x1: targetX, y1: sy(1.3), x2: targetX, y2: sy(0.8),
    stroke: "#2a9d5b", "stroke-width": 7, "stroke-linecap": "round",
    opacity: .9
  }));
  const targetLabel = svgEl("text", {
    x: targetX - 9, y: sy(1.05) + 4,
    "text-anchor": "end", fill: "#217a47", "font-size": 11
  });
  targetLabel.textContent = "靶窗 0.8–1.3 m";
  chart.appendChild(targetLabel);

  const launch = svgEl("circle", {
    cx: sx(0), cy: sy(1.0), r: 4.5,
    fill: "#111827", stroke: "white", "stroke-width": 1.5
  });
  chart.appendChild(launch);
  const launchLabel = svgEl("text", {
    x: sx(0) + 8, y: sy(1.0) - 9,
    fill: "#374151", "font-size": 11
  });
  launchLabel.textContent = "发射点";
  chart.appendChild(launchLabel);

  const pathsGroup = svgEl("g", {
    id: "paths", "clip-path": "url(#plotClip)"
  });
  chart.appendChild(pathsGroup);
  for (const curve of curves) {
    const path = svgEl("path", {
      d: pathData(curve.points),
      class: "curve",
      "data-id": curve.id,
      stroke: curveColor(curve)
    });
    path.addEventListener("click", ev => {
      ev.stopPropagation();
      selectCurve(curve.id);
    });
    path.addEventListener("mousemove", ev => showTooltip(curve, ev));
    path.addEventListener("mouseleave", hideTooltip);
    pathsGroup.appendChild(path);
  }
  chart.appendChild(svgEl("path", {
    id: "selectedOutline", class: "selected-outline", display: "none"
  }));
  chart.appendChild(svgEl("path", {
    id: "selectedLine", class: "selected-line", display: "none"
  }));
  chart.addEventListener("click", () => {});
}

function showTooltip(curve, event) {
  tooltip.innerHTML =
    `<strong>${curve.id}</strong>　${labelMap[curve.category]}<br>` +
    `时长 ${fmt(curve.T, 3)} s　初速 ${fmt(curve.V0, 1)} m/s　质量 ${fmt(curve.mass, 1)} g<br>` +
    `最高点 ${fmt(curve.apex, 3)} m　后段攻角 ${fmt(curve.alphaLate, 1)}°　重心 ${cgDisplay(curve)}`;
  tooltip.style.display = "block";
  const pad = 14;
  const x = Math.min(event.clientX + 16, window.innerWidth - tooltip.offsetWidth - pad);
  const y = Math.min(event.clientY + 16, window.innerHeight - tooltip.offsetHeight - pad);
  tooltip.style.left = `${Math.max(pad, x)}px`;
  tooltip.style.top = `${Math.max(pad, y)}px`;
}
function hideTooltip() { tooltip.style.display = "none"; }

function visibleCurves() {
  return curves.filter(curve => !curve.hidden && matches(curve));
}

function updateChart() {
  const shown = visibleCurves();
  const count = shown.length;
  const opacity = count <= 30 ? 0.72 : count <= 120 ? 0.42 : 0.15;
  const width = count <= 30 ? 2.2 : count <= 120 ? 1.8 : 1.45;
  const visibleIds = new Set(shown.map(c => c.id));
  document.querySelectorAll("#paths .curve").forEach(path => {
    const id = path.dataset.id;
    const curve = byId.get(id);
    if (!visibleIds.has(id)) {
      path.style.display = "none";
      return;
    }
    path.style.display = "";
    path.setAttribute("stroke-width", width);
    path.style.opacity = id === selectedId ? 0 : opacity;
  });
  const selected = byId.get(selectedId);
  const outline = document.getElementById("selectedOutline");
  const line = document.getElementById("selectedLine");
  if (selected && !selected.hidden && matches(selected)) {
    const d = pathData(selected.points);
    outline.setAttribute("d", d);
    line.setAttribute("d", d);
    outline.style.display = "";
    line.style.display = "";
    line.setAttribute("stroke", curveColor(selected));
  } else {
    outline.style.display = "none";
    line.style.display = "none";
  }
  document.getElementById("summary-shown").textContent = `当前显示 ${count} 条`;
}

function renderList() {
  const filtered = curves.filter(matches);
  listEl.innerHTML = "";
  const fragment = document.createDocumentFragment();
  for (const curve of filtered) {
    const row = document.createElement("div");
    row.className = "row" +
      (curve.id === selectedId ? " selected" : "") +
      (curve.hidden ? " hidden-row" : "");
    row.dataset.id = curve.id;
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = !curve.hidden;
    checkbox.title = "显示或隐藏这条曲线";
    checkbox.addEventListener("click", ev => ev.stopPropagation());
    checkbox.addEventListener("change", () => {
      curve.hidden = !checkbox.checked;
      row.classList.toggle("hidden-row", curve.hidden);
      updateChart();
      updateCounts(filtered.length);
    });
    const swatch = document.createElement("div");
    swatch.className = "swatch";
    swatch.style.background = curveColor(curve);
    const text = document.createElement("div");
    text.innerHTML =
      `<div class="row-title">${curve.id} · ${fmt(curve.T, 3)} s · ${fmt(curve.V0, 1)} m/s</div>` +
      `<div class="row-sub">${fmt(curve.mass, 1)} g · 后段 ${fmt(curve.alphaLate, 1)}° · 重心 ${cgDisplay(curve)}</div>`;
    const time = document.createElement("div");
    time.className = "time-tag";
    time.textContent = `${fmt(curve.apex, 2)} m`;
    row.append(checkbox, swatch, text, time);
    row.addEventListener("click", () => selectCurve(curve.id));
    fragment.appendChild(row);
  }
  listEl.appendChild(fragment);
  updateCounts(filtered.length);
}

function updateCounts(filteredCount) {
  document.getElementById("listCount").textContent =
    `筛选后 ${filteredCount} 条`;
  document.getElementById("summary-shown").textContent =
    `当前显示 ${visibleCurves().length} 条`;
}

function renderDetail() {
  const curve = byId.get(selectedId);
  if (!curve) {
    detailEl.innerHTML = "<div class='note'>没有可显示的曲线。</div>";
    return;
  }
  const color = curveColor(curve);
  const badge = document.createElement("span");
  badge.className = "badge";
  badge.style.background = color;
  badge.textContent = labelMap[curve.category];

  const pureText = cgList(curve.pureCgs);
  const coupledText = cgList(curve.coupledCgs);
  const sourceText = curve.diagnosticOnly
    ? "无配平限制诊断网格（仅用于理论上限）"
    : `${curve.source}${curve.legacy ? "（使用旧表）" : "（当前主表）"}`;
  const statusText = curve.diagnosticOnly
    ? "不在正式配平可行性结论中"
    : (curve.category === "pure"
      ? `纯俯仰可配平，最佳余量 ${fmt(curve.pureMargin, 2)}°`
      : curve.category === "coupled"
        ? `仅允许偏航滚转耦合，最佳余量 ${fmt(curve.coupledMargin, 2)}°`
        : `37–45 mm 均不可配平，最优耦合余量 ${fmt(curve.coupledMargin, 2)}°`);
  const diagnosticText = curve.diagnostic ? "是" : "否";

  detailEl.innerHTML = `
    <div class="detail-top">
      <span class="detail-id">${curve.id}</span>
      <span class="badge" style="background:${color}">${labelMap[curve.category]}</span>
      <span style="color:var(--muted);font-size:12px">${statusText}</span>
    </div>
    <div class="metrics">
      <div class="metric"><div class="label">飞行时长</div><div class="value">${fmt(curve.T, 3)} s</div></div>
      <div class="metric"><div class="label">最高点</div><div class="value">${fmt(curve.apex, 3)} m</div></div>
      <div class="metric"><div class="label">下降段攻角</div><div class="value">${fmt(curve.alphaLate, 1)}°</div></div>
      <div class="metric"><div class="label">质量</div><div class="value">${fmt(curve.mass, 1)} g</div></div>
      <div class="metric"><div class="label">初速度</div><div class="value">${fmt(curve.V0, 1)} m/s</div></div>
      <div class="metric"><div class="label">重心</div><div class="value small">${cgDisplay(curve)}</div></div>
    </div>
    <div class="detail-grid">
      <div class="kv">
        <div class="kv-row"><div class="k">前段攻角</div><div class="v">${fmt(curve.alphaEarly, 1)}°</div></div>
        <div class="kv-row"><div class="k">攻角切换时刻</div><div class="v">${fmt(curve.switchTime, 2)} s</div></div>
        <div class="kv-row"><div class="k">靶面落点高度</div><div class="v">${fmt(curve.targetZ, 3)} m</div></div>
        <div class="kv-row"><div class="k">到达速度 / 最低速度</div><div class="v">${fmt(curve.arrivalV, 2)} / ${fmt(curve.minV, 2)} m/s</div></div>
      </div>
      <div class="kv">
        <div class="kv-row"><div class="k">纯俯仰可行重心</div><div class="v">${pureText}</div></div>
        <div class="kv-row"><div class="k">允许耦合可行重心</div><div class="v">${coupledText}</div></div>
        <div class="kv-row"><div class="k">理想诊断轨迹</div><div class="v">${diagnosticText}</div></div>
        <div class="kv-row"><div class="k">数据来源</div><div class="v">${sourceText}</div></div>
      </div>
    </div>
    <div class="note">
      重心不改变二维弹道的几何形状，只决定四片舵能否保持对应攻角。页面按 37–45 mm 重心评估可行性；选中诊断曲线时，重心显示为“无（诊断）”。
    </div>`;
}

function selectCurve(id) {
  if (!byId.has(id)) return;
  selectedId = id;
  document.querySelectorAll(".row").forEach(row => {
    row.classList.toggle("selected", row.dataset.id === selectedId);
  });
  const selected = byId.get(id);
  if (selected.hidden) selected.hidden = false;
  renderDetail();
  updateChart();
  renderList();
  const row = listEl.querySelector(`[data-id="${id}"]`);
  if (row) row.scrollIntoView({ block: "nearest" });
}

function applyFilter() {
  renderList();
  updateChart();
  renderDetail();
}

function init() {
  const nOfficial = stats.official;
  const nDiagOnly = stats.diagnosticOnly;
  document.getElementById("subtitle").textContent =
    `收录全量扫参中未越界、命中靶窗且飞行时间 ≥ ${stats.minTime.toFixed(1)} s 的 ${nOfficial} 条唯一轨迹，` +
    `再叠加无配平限制诊断前 30 条中的 ${nDiagOnly} 条额外轨迹，共 ${stats.total} 条。` +
    `每条曲线均可点击查看数据，也可通过勾选框单独隐藏。`;
  document.getElementById("summary-total").textContent = `共 ${stats.total} 条`;
  document.getElementById("minTimeValue").textContent = `${minTime.toFixed(2)} s`;

  document.getElementById("minTime").addEventListener("input", ev => {
    minTime = Number(ev.target.value);
    document.getElementById("minTimeValue").textContent = `${minTime.toFixed(2)} s`;
    applyFilter();
  });
  document.getElementById("category").addEventListener("change", ev => {
    category = ev.target.value;
    applyFilter();
  });
  document.getElementById("search").addEventListener("input", ev => {
    searchText = ev.target.value.trim();
    applyFilter();
  });
  document.getElementById("showFiltered").addEventListener("click", () => {
    curves.filter(matches).forEach(curve => { curve.hidden = false; });
    applyFilter();
  });
  document.getElementById("hideFiltered").addEventListener("click", () => {
    curves.filter(matches).forEach(curve => { curve.hidden = true; });
    applyFilter();
  });
  document.getElementById("hideSelected").addEventListener("click", () => {
    const selected = byId.get(selectedId);
    if (!selected) return;
    selected.hidden = true;
    const next = curves.find(curve => !curve.hidden && matches(curve));
    selectedId = next ? next.id : selectedId;
    applyFilter();
  });
  document.getElementById("showAll").addEventListener("click", () => {
    curves.forEach(curve => { curve.hidden = false; });
    applyFilter();
  });

  drawBase();
  renderList();
  updateChart();
  renderDetail();
}
init();
</script>
</body>
</html>
"""


def main():
    payload = build_payload()
    output = HERE / "长时长轨迹交互图.html"
    output.write_text(render_html(payload), encoding="utf-8")
    print(
        f"{output} | curves={payload['stats']['total']} | "
        f"official={payload['stats']['official']} | "
        f"diagnostic_only={payload['stats']['diagnosticOnly']}"
    )


if __name__ == "__main__":
    main()
