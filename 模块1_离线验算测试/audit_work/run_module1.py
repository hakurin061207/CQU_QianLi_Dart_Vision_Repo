#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 1 offline verification for the dart aerodynamic dataset.

Reads windtunn-main only. Writes every generated file under this audit_work
directory. Uses the corrected moment-transfer convention:

    M_new = M_old + (ref - new) x F
"""

from __future__ import annotations

import csv
import json
import math
import os
from itertools import product
from pathlib import Path

import numpy as np
from scipy.optimize import linprog


HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parents[1]
WIND = PROJECT_ROOT / "windtunn-main"
AERO_DIR = WIND / "guidance_sim" / "aero"
MAIN_CSV = AERO_DIR / "aero_table.csv"
LEGACY_CSV = AERO_DIR / "aero_table_t0_546_legacy.csv"
DELTA_CSV = AERO_DIR / "delta_table_v5.csv"
MASS_JSON = WIND / "openfoam" / "airframe-sweep" / "cad" / "v1" / "cfd" / "mass_properties.json"
ASSEMBLY_JSON = WIND / "openfoam" / "airframe-sweep" / "cad" / "v1" / "cfd" / "airframe_assembly.json"
DAMP_JSON = AERO_DIR / "damp_defaults.json"

COEFFS = ("CL", "CD", "Cm", "CY", "Cl", "Cn")
MASS = 0.1833
G = 9.81
RHO = 1.225
D_PLANE = 25.23
Z_TARGET = 1.0
HIT_HALF_HEIGHT = 0.30
DT = 0.002
T_RAMP = 0.15


def cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def shift_moment(moment_ref, force, ref, com):
    delta_m = cross(
        [ref[i] - com[i] for i in range(3)],
        force,
    )
    return [moment_ref[i] + delta_m[i] for i in range(3)]


def loc(values, x):
    arr = np.asarray(values, dtype=float)
    xc = float(np.clip(x, arr[0], arr[-1]))
    if len(arr) == 1:
        return 0, 0.0
    if xc <= arr[0]:
        return 0, 0.0
    if xc >= arr[-1]:
        return len(arr) - 2, 1.0
    i = int(np.searchsorted(arr, xc, side="right") - 1)
    i = max(0, min(i, len(arr) - 2))
    w = (xc - arr[i]) / (arr[i + 1] - arr[i])
    return i, float(w)


class Table:
    def __init__(self, path):
        self.path = Path(path)
        meta = {}
        rows = []
        with open(self.path, encoding="utf-8-sig") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                if s.startswith("#"):
                    for tok in s.lstrip("#").split():
                        if "=" in tok:
                            k, v = tok.split("=", 1)
                            meta[k] = v
                    continue
                if s.startswith("V,"):
                    continue
                vals = s.split(",")
                rows.append([float(x) for x in vals])
        self.meta = meta
        self.rows = np.asarray(rows, dtype=float)
        self.V = sorted(set(self.rows[:, 0]))
        self.alpha = sorted(set(self.rows[:, 1]))
        self.beta = sorted(set(self.rows[:, 2]))
        self.V_index = {v: i for i, v in enumerate(self.V)}
        self.a_index = {a: i for i, a in enumerate(self.alpha)}
        self.b_index = {b: i for i, b in enumerate(self.beta)}
        self.grid = np.full((len(self.V), len(self.alpha), len(self.beta), 6), np.nan)
        for r in self.rows:
            i = self.V_index[r[0]]
            j = self.a_index[r[1]]
            k = self.b_index[r[2]]
            self.grid[i, j, k, :] = r[6:12]
        if np.isnan(self.grid).any():
            raise ValueError(f"{self.path} has missing grid cells")

    def coeffs(self, V, alpha, beta):
        i, wv = loc(self.V, V)
        j, wa = loc(self.alpha, alpha)
        k, wb = loc(self.beta, beta)
        c = np.zeros(6)
        for dv, wv0 in ((0, 1 - wv), (1, wv)):
            for da, wa0 in ((0, 1 - wa), (1, wa)):
                for db, wb0 in ((0, 1 - wb), (1, wb)):
                    c += wv0 * wa0 * wb0 * self.grid[i + dv, j + da, k + db, :]
        return {name: float(c[n]) for n, name in enumerate(COEFFS)}

    def row(self, V, alpha, beta):
        return self.grid[self.V_index[V], self.a_index[alpha], self.b_index[beta]]


class Uniform2D:
    def __init__(self, vmin, vmax, dv, amin, amax, da, grid):
        self.vmin = float(vmin)
        self.vmax = float(vmax)
        self.dv = float(dv)
        self.amin = float(amin)
        self.amax = float(amax)
        self.da = float(da)
        self.grid = np.asarray(grid, dtype=float)
        self.nv, self.na = self.grid.shape[:2]

    def eval(self, V, alpha):
        vc = float(np.clip(V, self.vmin, self.vmax))
        ac = float(np.clip(alpha, self.amin, self.amax))
        fi = (vc - self.vmin) / self.dv
        fj = (ac - self.amin) / self.da
        i = min(max(int(math.floor(fi)), 0), self.nv - 2)
        j = min(max(int(math.floor(fj)), 0), self.na - 2)
        ti = fi - i
        tj = fj - j
        g = self.grid
        return (
            (1 - ti) * (1 - tj) * g[i, j]
            + ti * (1 - tj) * g[i + 1, j]
            + (1 - ti) * tj * g[i, j + 1]
            + ti * tj * g[i + 1, j + 1]
        )


def build_uniform(table, beta_index, coeff_indices):
    vmin, vmax = min(table.V), max(table.V)
    amin, amax = min(table.alpha), max(table.alpha)
    vs = np.arange(vmin, vmax + 1e-9, 0.05)
    aa = np.arange(amin, amax + 1e-9, 0.25)
    grid = np.zeros((len(vs), len(aa), len(coeff_indices)))
    for i, v in enumerate(vs):
        iv, wv = loc(table.V, v)
        for j, a in enumerate(aa):
            ja, wa = loc(table.alpha, a)
            val = np.zeros(6)
            for dv, wv0 in ((0, 1 - wv), (1, wv)):
                for da, wa0 in ((0, 1 - wa), (1, wa)):
                    val += wv0 * wa0 * table.grid[iv + dv, ja + da, beta_index, :]
            grid[i, j, :] = val[list(coeff_indices)]
    return Uniform2D(vmin, vmax, 0.05, amin, amax, 0.25, grid)


def force_unit_B(alpha_deg, beta_deg, CL, CD, CY):
    a = math.radians(alpha_deg)
    b = math.radians(beta_deg)
    xh = np.array(
        [
            math.cos(a) * math.cos(b),
            math.sin(b),
            math.sin(a) * math.cos(b),
        ],
        dtype=float,
    )
    zhat = np.array([0.0, 0.0, 1.0])
    zs = zhat - np.dot(zhat, xh) * xh
    zs = zs / np.linalg.norm(zs)
    ys = np.cross(zs, xh)
    return CD * (-xh) + CL * (-zs) + CY * ys


def shift_coeff_by_x(coeff_ref, force_unit, x_com, L_ref):
    dm_unit = np.cross(np.array([-x_com, 0.0, 0.0]), np.asarray(force_unit, dtype=float))
    return np.asarray(coeff_ref, dtype=float) + dm_unit / L_ref


def ols_slope(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    xm = x.mean()
    ym = y.mean()
    den = np.sum((x - xm) ** 2)
    if den == 0:
        return float("nan")
    return float(np.sum((x - xm) * (y - ym)) / den)


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow(row)


def sanitize_json(value):
    if isinstance(value, dict):
        return {str(k): sanitize_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_json(v) for v in value]
    if isinstance(value, (np.floating, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def base_flags(table_source="MAIN_935", v_status="IN_TABLE", beta_status="IN_TABLE",
               delta_range="N/A", anchor_condition="N/A"):
    return {
        "table_source": table_source,
        "v_status": v_status,
        "beta_status": beta_status,
        "delta_range": delta_range,
        "anchor_condition": anchor_condition,
    }


def alpha_schedule(t, alpha_early, alpha_late, t_switch, t_ramp):
    if t_ramp <= 0.0:
        return float(alpha_late if t >= t_switch else alpha_early)
    if t <= t_ramp:
        return float(alpha_early * t / t_ramp)
    if t <= t_switch:
        return float(alpha_early)
    if t <= t_switch + t_ramp:
        return float(
            alpha_early
            + (alpha_late - alpha_early) * (t - t_switch) / t_ramp
        )
    return float(alpha_late)


def rk4_step(state, t, dt, alpha_early, alpha_late, t_switch, t_ramp, slice_cl_cd):
    def deriv(tt, yy):
        x, z, vx, vz = yy
        V = math.hypot(vx, vz)
        gamma = math.atan2(vz, vx)
        alpha = alpha_schedule(tt, alpha_early, alpha_late, t_switch, t_ramp)
        CL, CD = slice_cl_cd.eval(V, alpha)
        qS = 0.5 * RHO * V * V * getattr(slice_cl_cd, "S_ref", 0.010306121)
        L = qS * CL
        D = qS * CD
        ax = (-D * math.cos(gamma) - L * math.sin(gamma)) / MASS
        az = (-D * math.sin(gamma) + L * math.cos(gamma)) / MASS - G
        return np.array([vx, vz, ax, az], dtype=float)

    y = np.asarray(state, dtype=float)
    k1 = deriv(t, y)
    k2 = deriv(t + 0.5 * dt, y + 0.5 * dt * k1)
    k3 = deriv(t + 0.5 * dt, y + 0.5 * dt * k2)
    k4 = deriv(t + dt, y + dt * k3)
    return y + (dt / 6.0) * (k1 + 2 * k2 + 2 * k3 + k4)


class HybridReference2D:
    def __init__(self, main_slice, legacy_slice):
        self.main = main_slice
        self.legacy = legacy_slice

    def eval(self, V, alpha):
        if V >= 20.0:
            return self.legacy.eval(V, alpha)
        return self.main.eval(V, alpha)


def integrate_trajectory(
    V0, theta0, alpha_early, t_switch, t_ramp,
    slice_cl_cd, alpha_late=0.0, mode="RAMP_ALPHA", table_source="MAIN_935",
):
    gamma0 = math.radians(theta0)
    state = np.array(
        [0.0, 1.0, V0 * math.cos(gamma0), V0 * math.sin(gamma0)],
        dtype=float,
    )
    t = 0.0
    times = [0.0]
    states = [state.copy()]
    V_vals = [V0]
    event = None
    event_state = None
    event_time = None
    while t < 6.0 - 1e-12:
        new_state = rk4_step(
            state, t, DT, alpha_early, alpha_late, t_switch, t_ramp, slice_cl_cd
        )
        dt = DT
        x0, z0 = state[0], state[1]
        x1, z1 = new_state[0], new_state[1]
        taus = []
        if x0 < D_PLANE <= x1:
            den = x1 - x0
            if abs(den) > 1e-15:
                taus.append(((D_PLANE - x0) / den, "plane"))
        if z0 > 0.0 >= z1:
            den = z1 - z0
            if abs(den) > 1e-15:
                taus.append(((0.0 - z0) / den, "ground"))
        if taus:
            tau, event = min(taus, key=lambda item: item[0])
            tau = float(np.clip(tau, 0.0, 1.0))
            event_state = state + tau * (new_state - state)
            event_time = t + tau * dt
            times.append(event_time)
            states.append(event_state.copy())
            V_vals.append(float(np.hypot(event_state[2], event_state[3])))
            state = new_state
            t += dt
            break
        state = new_state
        t += dt
        times.append(t)
        states.append(state.copy())
        V_vals.append(float(np.hypot(state[2], state[3])))

    tarr = np.asarray(times)
    st = np.asarray(states)
    vv = np.asarray(V_vals)
    xarr = st[:, 0]
    zarr = st[:, 1]
    vxarr = st[:, 2]
    vzarr = st[:, 3]
    reached = event == "plane"
    T_plane = float(event_time) if reached else float("nan")
    if reached:
        x_at_D = float(event_state[0])
        z_at_D = float(event_state[1])
        V_at_D = float(math.hypot(event_state[2], event_state[3]))
        gamma_at_D = float(math.degrees(math.atan2(event_state[3], event_state[2])))
    else:
        x_at_D = float("nan")
        z_at_D = float("nan")
        V_at_D = float("nan")
        gamma_at_D = float("nan")
    T_ground = float(event_time) if event == "ground" else float("nan")
    x_ground = float(event_state[0]) if event == "ground" else float("nan")
    Vmin = float(np.min(vv))
    Vmax = float(np.max(vv))
    below = float(np.mean(vv < 10.0 - 1e-9) * 100.0)
    above = float(np.mean(vv > 20.0 + 1e-9) * 100.0)
    if below > 0 and above > 0:
        v_status = "EXTRAP_BOTH_V"
    elif above > 0:
        v_status = "EXTRAP_HIGH_V"
    elif below > 0:
        v_status = "EXTRAP_LOW_V"
    else:
        v_status = "IN_TABLE"
    hit_window = bool(
        reached
        and z_at_D > 0.0
        and abs(z_at_D - Z_TARGET) <= HIT_HALF_HEIGHT
    )
    z_max = float(np.max(zarr))

    return {
        "times": tarr,
        "states": st,
        "V_hist": vv,
        "reached_plane": reached,
        "hit_window": hit_window,
        "T_plane_s": T_plane,
        "x_at_D_m": x_at_D,
        "z_at_D_m": z_at_D,
        "V_at_D_mps": V_at_D,
        "gamma_at_D_deg": gamma_at_D,
        "z_max_m": z_max,
        "x_ground_m": x_ground,
        "T_ground_s": T_ground,
        "V_min_mps": Vmin,
        "V_max_mps": Vmax,
        "pct_steps_V_below_10": below,
        "pct_steps_V_above_20": above,
        "v_status": v_status,
        "mode": mode,
        "table_source": table_source,
        "params": {
            "V0": V0,
            "theta0_deg": theta0,
            "alpha_early_deg": alpha_early,
            "alpha_late_deg": alpha_late,
            "t_switch_s": t_switch,
            "t_ramp_s": t_ramp,
        },
    }


def lateral_double_integral(times, Vs, alphas, t_start, accel_fn):
    T = float(times[-1])
    if T <= t_start + 1e-12:
        return 0.0
    ts = [t_start]
    ts += [float(t) for t in times if t > t_start + 1e-12]
    ts = np.asarray(sorted(set(ts)), dtype=float)
    vs = np.interp(ts, times, Vs)
    aa = np.interp(ts, times, alphas)
    acc = np.asarray([accel_fn(float(v), float(a)) for v, a in zip(vs, aa)], dtype=float)
    vel = np.zeros_like(ts)
    pos = np.zeros_like(ts)
    for i in range(1, len(ts)):
        dt = ts[i] - ts[i - 1]
        vel[i] = vel[i - 1] + 0.5 * (acc[i - 1] + acc[i]) * dt
        pos[i] = pos[i - 1] + 0.5 * (vel[i - 1] + vel[i]) * dt
    return float(pos[-1])


def main():
    main_table = Table(MAIN_CSV)
    legacy_table = Table(LEGACY_CSV)
    S_ref = float(main_table.meta["S_REF"])
    L_ref = float(main_table.meta["L_REF"])
    rho = float(main_table.meta.get("RHO", RHO))
    moment_ref_text = main_table.meta.get("MOMENT_REF", "")
    mass_com = json.loads(MASS_JSON.read_text(encoding="utf-8"))["com_B"]

    sign_test = shift_moment(
        [0.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 0.0, 0.0], [0.05, 0.0, 0.0]
    )
    assert np.allclose(sign_test, [0.0, -0.05, 0.0]), sign_test
    assert moment_ref_text in ("0,0,0", "0.0,0.0,0.0")
    assert np.allclose(mass_com, [0.0, 0.0, 0.0])

    d0 = main_table.coeffs(20.0, 0.0, 0.0)
    # Recreate delta_lookup fallback exactly as present in the repository.
    fallback = {
        "CL": -0.008409,
        "CD": 0.143943,
        "Cm": 0.004717,
        "CY": -0.003182,
        "Cl": -0.002579,
        "Cn": 0.002909,
    }
    d0_max_diff = max(abs(d0[k] - fallback[k]) for k in COEFFS)

    # ---------------- Task 1.1 ----------------
    longitudinal_rows = []
    speed_rows = []
    cl_span_v15 = (
        main_table.coeffs(15.0, 30.0, 0.0)["CL"]
        - main_table.coeffs(15.0, -30.0, 0.0)["CL"]
    )
    for v in (10.0, 15.0, 20.0):
        for a in main_table.alpha:
            c = main_table.coeffs(v, a, 0.0)
            longitudinal_rows.append(
                {
                    "V_mps": v,
                    "alpha_deg": a,
                    "CL": c["CL"],
                    "CD": c["CD"],
                    "Cm": c["Cm"],
                    "L_D": c["CL"] / c["CD"],
                    **base_flags(v_status="IN_TABLE", beta_status="IN_TABLE"),
                }
            )
    for a in main_table.alpha:
        vals = {v: main_table.coeffs(v, a, 0.0) for v in (10.0, 15.0, 20.0)}
        cls = [vals[v]["CL"] for v in (10.0, 15.0, 20.0)]
        cds = [vals[v]["CD"] for v in (10.0, 15.0, 20.0)]
        cl_rng = max(cls) - min(cls)
        cd_rng = max(cds) - min(cds)
        cd_rel = max(abs(vals[v]["CD"] - vals[15.0]["CD"]) / vals[15.0]["CD"] for v in (10.0, 20.0))
        speed_rows.append(
            {
                "alpha_deg": a,
                "CL_V10": vals[10.0]["CL"],
                "CL_V15": vals[15.0]["CL"],
                "CL_V20": vals[20.0]["CL"],
                "CL_max_abs_diff": cl_rng,
                "CL_div_CL_span_V15": cl_rng / cl_span_v15,
                "CD_V10": vals[10.0]["CD"],
                "CD_V15": vals[15.0]["CD"],
                "CD_V20": vals[20.0]["CD"],
                "CD_max_abs_diff": cd_rng,
                "CD_max_rel_vs_V15": cd_rel,
                **base_flags(v_status="IN_TABLE", beta_status="IN_TABLE"),
            }
        )
    longitudinal_summary = {}
    for v in (10.0, 15.0, 20.0):
        vals = [
            (a, main_table.coeffs(v, a, 0.0)["CL"] / main_table.coeffs(v, a, 0.0)["CD"])
            for a in main_table.alpha
        ]
        a_best, ld_best = max(vals, key=lambda t: t[1])
        cl_vals = [main_table.coeffs(v, a, 0.0)["CL"] for a in main_table.alpha]
        mon = all(cl_vals[i] < cl_vals[i + 1] - 1e-12 for i in range(len(cl_vals) - 1))
        segs = {}
        for lo, hi in ((0, 5), (5, 10), (10, 15), (15, 20), (20, 25), (25, 30)):
            c0 = main_table.coeffs(v, lo, 0.0)["CL"]
            c1 = main_table.coeffs(v, hi, 0.0)["CL"]
            segs[f"{lo}_{hi}"] = (c1 - c0) / math.radians(hi - lo)
        max_slope = max(segs.values())
        slow = [k for k, val in segs.items() if val < 0.5 * max_slope]
        longitudinal_summary[str(int(v))] = {
            "L_D_max": ld_best,
            "alpha_best_LD_deg": a_best,
            "CL_monotonic_in_alpha": mon,
            "stall_peak_present": not mon,
            "CL_slope_per_rad_segments": segs,
            "slow_growth_segments_below_half_peak": slow,
        }

    speed_summary = {
        "CL_span_V15": cl_span_v15,
        "max_abs_CL_diff_all_alpha": max(r["CL_max_abs_diff"] for r in speed_rows),
        "max_CL_diff_over_CL_span_V15": max(r["CL_div_CL_span_V15"] for r in speed_rows),
        "max_abs_CD_diff": max(r["CD_max_abs_diff"] for r in speed_rows),
        "max_CD_rel_vs_V15": max(r["CD_max_rel_vs_V15"] for r in speed_rows),
        "cfd_end_convergence_reference": "2%-3%",
    }

    # Lateral derivatives and acceleration
    lateral_rows = []
    lateral_derivative_rows = []
    beta_values = [-5.0, -2.5, 0.0, 2.5, 5.0]
    cy_beta_by_v = {}
    for v in main_table.V:
        cy_vals = [main_table.coeffs(v, 0.0, b)["CY"] for b in beta_values]
        cy_beta_by_v[v] = ols_slope(np.radians(beta_values), cy_vals)
    for v in (10.0, 15.0, 20.0):
        cy = {b: main_table.coeffs(v, 0.0, b)["CY"] for b in beta_values}
        row = {
            "V_mps": v,
            "CY_beta_reg_all5_per_rad": ols_slope(
                np.radians(beta_values), [cy[b] for b in beta_values]
            ),
            "CY_beta_reg_pos_per_rad": ols_slope(
                np.radians([0.0, 2.5, 5.0]), [cy[0.0], cy[2.5], cy[5.0]]
            ),
            "CY_beta_reg_neg_per_rad": ols_slope(
                np.radians([-5.0, -2.5, 0.0]), [cy[-5.0], cy[-2.5], cy[0.0]]
            ),
            "CY_beta_cd5_per_rad": (cy[5.0] - cy[-5.0]) / math.radians(10.0),
            "CY_beta_cd2p5_per_rad": (cy[2.5] - cy[-2.5]) / math.radians(5.0),
            **base_flags(),
        }
        lateral_derivative_rows.append(row)
    for v in (10.0, 12.0, 15.0, 18.0, 20.0):
        for b in (-5.0, 5.0):
            c = main_table.coeffs(v, 0.0, b)
            qS = 0.5 * rho * v * v * S_ref
            ay = qS * c["CY"] / MASS
            lateral_rows.append(
                {
                    "V_mps": v,
                    "beta_deg": b,
                    "CY": c["CY"],
                    "a_y_signed_mps2": ay,
                    "a_y_mag_mps2": abs(ay),
                    "a_y_mag_G": abs(ay) / G,
                    **base_flags(),
                }
            )

    # ---------------- Task 1.2 ----------------
    idx0 = main_table.b_index[0.0]
    idxb5p = main_table.b_index[5.0]
    idxb5m = main_table.b_index[-5.0]
    slice_main_clcd = build_uniform(main_table, idx0, [0, 1])
    slice_legacy_clcd = build_uniform(legacy_table, legacy_table.b_index[0.0], [0, 1])
    slice_main_clcd.S_ref = S_ref
    slice_legacy_clcd.S_ref = S_ref
    cy_main_pos5 = build_uniform(main_table, idxb5p, [3])
    cy_main_neg5 = build_uniform(main_table, idxb5m, [3])
    hybrid_clcd = HybridReference2D(slice_main_clcd, slice_legacy_clcd)
    hybrid_clcd.S_ref = S_ref

    v0_values = (18.0, 20.0, 22.0, 24.0, 26.0, 28.0)
    theta_values = (25.0, 30.0, 35.0, 40.0, 45.0)
    alpha_early_values = (0.0, 5.0, 8.0, 10.0, 12.0, 15.0)
    t_switch_values = (0.6, 0.9, 1.1, 1.3)

    traj_rows = []
    lateral_case_rows = []
    raw_trajectories = []
    run_count = 0

    def process_trajectory(
        tr, run_id, beta_status_main="IN_TABLE", append_to_main=True,
        compute_lateral=True,
    ):
        nonlocal run_count
        run_count += 1
        p = tr["params"]
        row = {
            "run_id": run_id,
            "mode": tr["mode"],
            "table_source": tr["table_source"],
            "v_status": tr["v_status"],
            "beta_status": "IN_TABLE",
            "delta_range": "N/A",
            "anchor_condition": "N/A",
            "V0_mps": p["V0"],
            "theta0_deg": p["theta0_deg"],
            "alpha_early_deg": p["alpha_early_deg"],
            "alpha_late_deg": p["alpha_late_deg"],
            "t_switch_s": p["t_switch_s"],
            "t_ramp_s": p["t_ramp_s"],
            "reached_plane": tr["reached_plane"],
            "hit_window": tr["hit_window"],
            "T_plane_s": tr["T_plane_s"],
            "z_at_D_m": tr["z_at_D_m"],
            "V_at_D_mps": tr["V_at_D_mps"],
            "gamma_at_D_deg": tr["gamma_at_D_deg"],
            "z_max_m": tr["z_max_m"],
            "x_ground_m": tr["x_ground_m"],
            "T_ground_s": tr["T_ground_s"],
            "V_min_mps": tr["V_min_mps"],
            "V_max_mps": tr["V_max_mps"],
            "pct_steps_V_below_10": tr["pct_steps_V_below_10"],
            "pct_steps_V_above_20": tr["pct_steps_V_above_20"],
            "dt_go_move_s": max(0.0, tr["T_plane_s"] - 1.2) if tr["reached_plane"] else 0.0,
            "dt_go_stop_s": max(0.0, tr["T_plane_s"] - 1.8) if tr["reached_plane"] else 0.0,
        }
        if append_to_main:
            traj_rows.append(row)

        if tr["reached_plane"] and compute_lateral:
            times = tr["times"]
            Vs = tr["V_hist"]
            aa = np.asarray(
                [
                    alpha_schedule(
                        t, p["alpha_early_deg"], p["alpha_late_deg"],
                        p["t_switch_s"], p["t_ramp_s"]
                    )
                    for t in times
                ],
                dtype=float,
            )

            def q_of(v):
                return 0.5 * rho * v * v * S_ref

            def ay_right_pm5(v, a):
                return q_of(v) * cy_main_neg5.eval(v, a)[0] / MASS

            def ay_left_pm5(v, a):
                return -q_of(v) * cy_main_pos5.eval(v, a)[0] / MASS

            def slope_v(v):
                return float(np.interp(v, sorted(cy_beta_by_v), [cy_beta_by_v[k] for k in sorted(cy_beta_by_v)]))

            def ay_right_extrap(v, a, mag_deg):
                cy = slope_v(v) * math.radians(-mag_deg)
                return q_of(v) * cy / MASS

            def ay_left_extrap(v, a, mag_deg):
                cy = slope_v(v) * math.radians(mag_deg)
                return -q_of(v) * cy / MASS

            for t_start, window in ((1.2, "move"), (1.8, "stop")):
                for label, beta_status, fn, direction in (
                    ("pm5_right", "IN_TABLE", ay_right_pm5, "right"),
                    ("pm5_left", "IN_TABLE", ay_left_pm5, "left"),
                    ("extrap10_right", "EXTRAP_BETA", lambda v, a: ay_right_extrap(v, a, 10.0), "right"),
                    ("extrap10_left", "EXTRAP_BETA", lambda v, a: ay_left_extrap(v, a, 10.0), "left"),
                    ("extrap15_right", "EXTRAP_BETA", lambda v, a: ay_right_extrap(v, a, 15.0), "right"),
                    ("extrap15_left", "EXTRAP_BETA", lambda v, a: ay_left_extrap(v, a, 15.0), "left"),
                ):
                    s = lateral_double_integral(times, Vs, aa, t_start, fn)
                    lateral_case_rows.append(
                        {
                            "run_id": run_id,
                            "mode": tr["mode"],
                            "table_source": tr["table_source"],
                            "v_status": tr["v_status"],
                            "beta_status": beta_status,
                            "delta_range": "N/A",
                            "anchor_condition": "N/A",
                            "V0_mps": p["V0"],
                            "theta0_deg": p["theta0_deg"],
                            "alpha_early_deg": p["alpha_early_deg"],
                            "t_switch_s": p["t_switch_s"],
                            "T_plane_s": tr["T_plane_s"],
                            "window": window,
                            "beta_case": label,
                            "direction": direction,
                            "s_max_m": s,
                            "abs_s_max_m": abs(s),
                        }
                    )
        return row

    for V0 in v0_values:
        for theta0 in theta_values:
            for alpha_early in alpha_early_values:
                for t_switch in t_switch_values:
                    tr = integrate_trajectory(
                        V0, theta0, alpha_early, t_switch, T_RAMP,
                        slice_main_clcd, alpha_late=0.0, mode="RAMP_ALPHA",
                        table_source="MAIN_935",
                    )
                    run_id = f"main_{len(raw_trajectories):04d}"
                    process_trajectory(tr, run_id)
                    raw_trajectories.append(tr)

    instant_rows = []
    for V0 in (18.0, 20.0, 24.0, 28.0):
        for t_switch in (0.9, 1.1):
            tr = integrate_trajectory(
                V0, 35.0, 10.0, t_switch, 0.0,
                slice_main_clcd, alpha_late=0.0,
                mode="INSTANT_ALPHA_UPPER_BOUND", table_source="MAIN_935",
            )
            row = process_trajectory(
                tr, f"instant_{len(instant_rows):02d}", append_to_main=False
            )
            instant_rows.append(row)

    # The electrical/control baseline supplied by the user:
    # V0 = 17 m/s, launch elevation = 36.1 deg.
    nominal_rows = []
    for alpha_early in alpha_early_values:
        for t_switch in t_switch_values:
            tr = integrate_trajectory(
                17.0, 36.1, alpha_early, t_switch, T_RAMP,
                slice_main_clcd, alpha_late=0.0, mode="RAMP_ALPHA",
                table_source="MAIN_935",
            )
            row = process_trajectory(
                tr, f"nominal_{len(nominal_rows):03d}",
                append_to_main=False, compute_lateral=True,
            )
            nominal_rows.append(row)

    # Fine scan around the actual baseline to check boundary behaviour.
    nominal_fine_rows = []
    for alpha_early in np.arange(0.0, 15.0 + 1e-9, 0.5):
        for t_switch in np.arange(0.60, 1.30 + 1e-9, 0.05):
            tr = integrate_trajectory(
                17.0, 36.1, float(alpha_early), float(t_switch), T_RAMP,
                slice_main_clcd, alpha_late=0.0, mode="RAMP_ALPHA",
                table_source="MAIN_935",
            )
            row = process_trajectory(
                tr, f"nominal_fine_{len(nominal_fine_rows):04d}",
                append_to_main=False, compute_lateral=False,
            )
            nominal_fine_rows.append(row)

    # Legacy reference trajectories for V0 in 22..28 only.
    legacy_summary_rows = []
    for V0 in (22.0, 24.0, 26.0, 28.0):
        for theta0 in theta_values:
            for alpha_early in alpha_early_values:
                for t_switch in t_switch_values:
                    tr = integrate_trajectory(
                        V0, theta0, alpha_early, t_switch, T_RAMP,
                        hybrid_clcd, alpha_late=0.0, mode="RAMP_ALPHA",
                        table_source="LEGACY_546_REF",
                    )
                    legacy_summary_rows.append(
                        {
                            "table_source": "LEGACY_546_REF",
                            "v_status": tr["v_status"],
                            "beta_status": "IN_TABLE",
                            "delta_range": "N/A",
                            "anchor_condition": "N/A",
                            "V0_mps": V0,
                            "theta0_deg": theta0,
                            "alpha_early_deg": alpha_early,
                            "t_switch_s": t_switch,
                            "reached_plane": tr["reached_plane"],
                            "hit_window": tr["hit_window"],
                            "T_plane_s": tr["T_plane_s"],
                            "z_at_D_m": tr["z_at_D_m"],
                            "V_at_D_mps": tr["V_at_D_mps"],
                            "z_max_m": tr["z_max_m"],
                        }
                    )

    # Trajectory aggregates
    traj_reached = [r for r in traj_rows if r["reached_plane"]]
    traj_hit = [r for r in traj_rows if r["hit_window"]]
    traj_in_hit = [r for r in traj_hit if r["v_status"] == "IN_TABLE"]
    traj_extrap_hit = [r for r in traj_hit if r["v_status"] != "IN_TABLE"]
    traj_v0_le20_hit = [r for r in traj_hit if r["V0_mps"] <= 20.0]
    traj_v0_gt20_hit = [r for r in traj_hit if r["V0_mps"] > 20.0]
    traj_v0_gt20_reached = [r for r in traj_reached if r["V0_mps"] > 20.0]
    nominal_hit = [r for r in nominal_rows if r["hit_window"]]
    nominal_in_table_hit = [r for r in nominal_hit if r["v_status"] == "IN_TABLE"]
    nominal_fine_hit = [r for r in nominal_fine_rows if r["hit_window"]]
    nominal_fine_in_table_hit = [
        r for r in nominal_fine_hit if r["v_status"] == "IN_TABLE"
    ]

    def best_by_time(rows):
        return max(rows, key=lambda r: r["T_plane_s"]) if rows else None

    def compact_best(r):
        if r is None:
            return None
        keys = (
            "run_id", "mode", "table_source", "v_status", "beta_status", "delta_range",
            "anchor_condition", "V0_mps", "theta0_deg", "alpha_early_deg",
            "t_switch_s", "T_plane_s", "z_at_D_m", "V_at_D_mps",
            "gamma_at_D_deg", "z_max_m", "hit_window",
        )
        return {k: r.get(k) for k in keys}

    # ---------------- Task 1.3 ----------------
    scan_values = [round(-0.10 + 0.005 * i, 6) for i in range(45)]
    for extra in (0.0, 0.09905, -0.07660):
        if not any(abs(x - extra) < 1e-9 for x in scan_values):
            scan_values.append(extra)
    scan_values = sorted(scan_values)

    def shifted_main(V, alpha, beta, x_com):
        c = main_table.coeffs(V, alpha, beta)
        f_unit = force_unit_B(alpha, beta, c["CL"], c["CD"], c["CY"])
        c_ref = np.array([c["Cl"], c["Cm"], c["Cn"]])
        cs = shift_coeff_by_x(c_ref, f_unit, x_com, L_ref)
        return c, cs

    def derivatives_at_x(x_com, V):
        cms = []
        for a in (-5.0, 0.0, 5.0):
            _, cs = shifted_main(V, a, 0.0, x_com)
            cms.append(cs[1])
        cm_reg = ols_slope(np.radians([-5.0, 0.0, 5.0]), cms)
        cm_cd5 = (cms[2] - cms[0]) / math.radians(10.0)
        cns = []
        for b in beta_values:
            _, cs = shifted_main(V, 0.0, b, x_com)
            cns.append(cs[2])
        cn_reg = ols_slope(np.radians(beta_values), cns)
        cn_cd5 = (cns[4] - cns[0]) / math.radians(10.0)
        cn_cd25 = (cns[3] - cns[1]) / math.radians(5.0)
        return cm_reg, cm_cd5, cn_reg, cn_cd5, cn_cd25

    neutral_points = {}
    for V in (10.0, 15.0, 20.0):
        cm0, _, cn0, _, _ = derivatives_at_x(0.0, V)
        cm1, _, cn1, _, _ = derivatives_at_x(0.01, V)
        dcm_dx = (cm1 - cm0) / 0.01
        dcn_dx = (cn1 - cn0) / 0.01
        x_np_pitch = -cm0 / dcm_dx if abs(dcm_dx) > 1e-15 else float("nan")
        x_np_yaw = -cn0 / dcn_dx if abs(dcn_dx) > 1e-15 else float("nan")
        neutral_points[str(int(V))] = {
            "x_np_pitch_m": float(x_np_pitch),
            "x_np_yaw_m": float(x_np_yaw),
        }

    cg_scan_rows = []
    for x in scan_values:
        for V in (10.0, 15.0, 20.0):
            cmr, cmd5, cnr, cnd5, cnd25 = derivatives_at_x(x, V)
            cg_scan_rows.append(
                {
                    "x_com_m": x,
                    "V_mps": V,
                    "Cm_alpha_reg_per_rad": cmr,
                    "Cm_alpha_cd5_per_rad": cmd5,
                    "Cn_beta_reg_per_rad": cnr,
                    "Cn_beta_cd5_per_rad": cnd5,
                    "Cn_beta_cd2p5_per_rad": cnd25,
                    "pitch_static_stable": cmr < 0.0,
                    "yaw_static_stable": cnr > 0.0,
                    **base_flags(),
                }
            )

    cg_anchor_rows = []
    for x in (0.0, 0.09905, -0.07660):
        for V in (10.0, 15.0, 20.0):
            cmr, cmd5, cnr, cnd5, cnd25 = derivatives_at_x(x, V)
            xnp = neutral_points[str(int(V))]["x_np_pitch_m"]
            cg_anchor_rows.append(
                {
                    "x_com_m": x,
                    "V_mps": V,
                    "Cm_alpha_reg_per_rad": cmr,
                    "Cm_alpha_cd5_per_rad": cmd5,
                    "Cn_beta_reg_per_rad": cnr,
                    "Cn_beta_cd5_per_rad": cnd5,
                    "Cn_beta_cd2p5_per_rad": cnd25,
                    "pitch_static_stable": cmr < 0.0,
                    "yaw_static_stable": cnr > 0.0,
                    "pitch_static_margin_fraction_Lref": (x - xnp) / L_ref,
                    **base_flags(),
                }
            )

    # delta table and zero-deflection baseline
    delta_rows = []
    with open(DELTA_CSV, encoding="utf-8-sig") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("tag,"):
                continue
            p = s.split(",")
            delta_rows.append(
                {
                    "tag": p[0],
                    "fins": [float(v) for v in p[1:5]],
                    "V": float(p[5]),
                    "alpha": float(p[6]),
                    "beta": float(p[7]),
                    "coeffs": [float(v) for v in p[8:14]],
                }
            )

    d0_coeff = main_table.coeffs(20.0, 0.0, 0.0)
    d0_f = force_unit_B(0.0, 0.0, d0_coeff["CL"], d0_coeff["CD"], d0_coeff["CY"])
    d0_m = np.array([d0_coeff["Cl"], d0_coeff["Cm"], d0_coeff["Cn"]])

    single_anchors = {}
    for row in delta_rows:
        fins = row["fins"]
        nz = [(i + 1, v) for i, v in enumerate(fins) if abs(v) > 1e-9]
        if len(nz) != 1:
            continue
        fin_i, ang = nz[0]
        if abs(abs(ang) - 10.0) > 1e-9:
            continue
        dr = row["coeffs"]
        # delta CSV coefficient order: CL, CD, Cm, CY, Cl, Cn
        dc = np.array([dr[4], dr[2], dr[5]], dtype=float) - d0_m
        ctot = {name: dr[i] for i, name in enumerate(COEFFS)}
        ftot = force_unit_B(0.0, 0.0, ctot["CL"], ctot["CD"], ctot["CY"])
        df_unit = ftot - d0_f
        single_anchors.setdefault(fin_i, {})["+" if ang > 0 else "-"] = {
            "dC_ref": np.asarray(dc, dtype=float),
            "dF_unit": np.asarray(df_unit, dtype=float),
        }

    def delta_vec_at_x(fin_i, sign, x_com):
        a = single_anchors[fin_i][sign]
        return shift_coeff_by_x(a["dC_ref"], a["dF_unit"], x_com, L_ref)

    def optimize_delta(x_com, limit_deg, mode, direction):
        # direction=+1 maximizes +Cm (nose up); -1 maximizes -Cm (nose down).
        scale = limit_deg / 10.0
        best = None
        for signs in product((1, -1), repeat=4):
            cols = []
            for i, s in enumerate(signs, start=1):
                sign_key = "+" if s > 0 else "-"
                cols.append(scale * delta_vec_at_x(i, sign_key, x_com))
            C = np.asarray(cols)  # 4 x 3
            cvec = C[:, 1]  # Cm column
            obj = -direction * cvec
            A_ub = None
            b_ub = None
            if mode == "PURE_PITCH":
                tol = 1e-4
                clv = C[:, 0]
                cnv = C[:, 2]
                A_ub = np.vstack([clv, -clv, cnv, -cnv])
                b_ub = np.full(4, tol)
            res = linprog(
                obj, A_ub=A_ub, b_ub=b_ub, bounds=[(0.0, 1.0)] * 4,
                method="highs",
            )
            if not res.success:
                continue
            y = np.clip(res.x, 0.0, 1.0)
            dc = y @ C
            val = direction * float(dc[1])
            if best is None or val > best["value"]:
                deltas = [signs[i] * limit_deg * float(y[i]) for i in range(4)]
                best = {
                    "value": val,
                    "dCl": float(dc[0]),
                    "dCm": float(dc[1]),
                    "dCn": float(dc[2]),
                    "deltas_deg": deltas,
                }
        return best

    def Cm_curve(x_com, V=20.0):
        aa = np.asarray(main_table.alpha, dtype=float)
        vals = []
        for a in aa:
            _, cs = shifted_main(V, float(a), 0.0, x_com)
            vals.append(float(cs[1]))
        return aa, np.asarray(vals)

    def trim_extreme(x_com, dmin, dmax, positive=True):
        aa, cm = Cm_curve(x_com, 20.0)
        dense = np.arange(-30.0, 30.0 + 1e-9, 0.02)
        cm_diag = np.interp(dense, aa, cm)
        feasible = (cm_diag + dmax >= -1e-12) & (cm_diag + dmin <= 1e-12)
        cand = dense >= 0.0 if positive else dense <= 0.0
        ok = dense[cand & feasible]
        if len(ok) == 0:
            return None
        alpha = float(np.max(ok) if positive else np.min(ok))
        if positive and alpha >= 30.0 - 1e-9:
            boundary = "TABLE_LIMIT_30"
        elif (not positive) and alpha <= -30.0 + 1e-9:
            boundary = "TABLE_LIMIT_NEG30"
        else:
            boundary = "LIMIT_REACHED"
        return {"alpha_deg": alpha, "boundary": boundary}

    v20_xnp = neutral_points["20"]["x_np_pitch_m"]
    trim_x_values = [0.0, 0.09905, -0.07660, v20_xnp + 0.10 * L_ref]
    # de-duplicate while preserving order
    trim_x_values = list(dict.fromkeys(round(x, 8) for x in trim_x_values))

    trim_rows = []
    delta_matrix_rows = []
    delta_matrix_json = {}

    for x in (0.0, 0.09905, -0.07660):
        delta_matrix_json[f"{x:.6f}"] = []
        for fin_i in (1, 2, 3, 4):
            for sign, ang in (("+", 10.0), ("-", -10.0)):
                dc = delta_vec_at_x(fin_i, sign, x)
                row = {
                    "x_com_m": x,
                    "fin": f"fin{fin_i}",
                    "delta_deg": ang,
                    "dCl": float(dc[0]),
                    "dCm": float(dc[1]),
                    "dCn": float(dc[2]),
                    **base_flags(
                        v_status="IN_TABLE",
                        beta_status="IN_TABLE",
                        delta_range="IN_LIMIT",
                        anchor_condition="IN_ANCHOR",
                    ),
                    "delta_source": "DELTA_TABLE_V5",
                }
                delta_matrix_rows.append(row)
                delta_matrix_json[f"{x:.6f}"].append(row)

    for x in trim_x_values:
        for limit in (10.0, 20.0):
            for mode in ("PURE_PITCH", "MAX_PITCH"):
                up = optimize_delta(x, limit, mode, +1)
                dn = optimize_delta(x, limit, mode, -1)
                trim_pos = trim_extreme(x, dn["dCm"], up["dCm"], positive=True)
                trim_neg = trim_extreme(x, dn["dCm"], up["dCm"], positive=False)
                trim_rows.append(
                    {
                        "x_com_m": x,
                        "V_mps": 20.0,
                        "mode": mode,
                        "delta_limit_deg": limit,
                        "dCm_max_up": up["dCm"],
                        "dCm_max_down": dn["dCm"],
                        "PURE_or_MAX_dCl_at_up": up["dCl"],
                        "PURE_or_MAX_dCn_at_up": up["dCn"],
                        "delta_fin1_up_deg": up["deltas_deg"][0],
                        "delta_fin2_up_deg": up["deltas_deg"][1],
                        "delta_fin3_up_deg": up["deltas_deg"][2],
                        "delta_fin4_up_deg": up["deltas_deg"][3],
                        "alpha_trim_max_pos_deg": trim_pos["alpha_deg"] if trim_pos else None,
                        "alpha_trim_max_pos_boundary": trim_pos["boundary"] if trim_pos else "NO_FEASIBLE_POINT",
                        "alpha_trim_max_neg_deg": trim_neg["alpha_deg"] if trim_neg else None,
                        "alpha_trim_max_neg_boundary": trim_neg["boundary"] if trim_neg else "NO_FEASIBLE_POINT",
                        **base_flags(
                            v_status="IN_TABLE",
                            beta_status="IN_TABLE",
                            delta_range="IN_LIMIT" if limit <= 10.0 else "DELTA_EXTRAPOLATED",
                            anchor_condition="ANCHOR_EXTRAPOLATED",
                        ),
                        "delta_source": "DELTA_TABLE_V5",
                    }
                )

    # ---------------- Task 1.4 ----------------
    code_occurrences = []
    annotation = {
        ("guidance_sim/aero/lookup_aero.py", 203): "internal load_damp when damp is None",
        ("guidance_sim/aero/lookup_aero.py", 273): "lookup_aero wrapper: omega_B=None; no damp",
        ("guidance_sim/aero/lookup_aero.py", 320): "self-test: omega_B=None; no damp",
        ("guidance_sim/aero/lookup_aero.py", 329): "self-test: omega_B=None; no damp",
        ("guidance_sim/aero/lookup_aero.py", 350): "self-test: omega_B=None; no damp",
        ("guidance_sim/aero/lookup_aero.py", 359): "self-test: explicit damp={}; no damp",
        ("guidance_sim/aero/lookup_aero.py", 360): "self-test: omega_B set and damp=None; loads VOID Cmq/Cnr",
        ("guidance_sim/aero/lookup_aero.py", 361): "self-test: direct load_damp; loads VOID Cmq/Cnr",
        ("guidance_sim/aero/lookup_aero.py", 364): "self-test: passes dict loaded from load_damp (VOID values possible)",
        ("guidance_sim/aero/lookup_aero.py", 374): "self-test: omega_B=None; no damp",
        ("guidance_sim/aero/test_wind_axis_parity.py", 71): "direct aero_forces without omega_B; no damp",
        ("openfoam/airframe-sweep/test_lookup_integration.py", 56): "lookup_aero wrapper; no damp",
        ("openfoam/airframe-sweep/test_lookup_integration.py", 66): "lookup_aero wrapper; no damp",
        ("openfoam/airframe-sweep/test_lookup_integration.py", 77): "lookup_aero wrapper; no damp",
        ("guidance_sim/sim_core/sim_core.py", 92): "placeholder.aero_forces; not lookup_aero damping path",
        ("guidance_sim/aero/delta_lookup.py", 14): "docstring example only",
        ("guidance_sim/aero/extract_damp.py", 20): "docstring reference only",
        ("guidance_sim/aero/placeholder.py", 22): "placeholder implementation",
        ("guidance_sim/aero/placeholder.py", 56): "placeholder wrapper",
    }
    pat = [
        ("AeroTable.aero_forces", "AeroTable.aero_forces"),
        (".aero_forces(", "aero_forces"),
        ("lookup_aero(", "lookup_aero"),
        ("load_damp(", "load_damp"),
    ]
    for pyf in WIND.rglob("*.py"):
        rel = pyf.relative_to(WIND).as_posix()
        try:
            lines = pyf.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(lines, 1):
            if any(p in line for p, _ in pat):
                key = (rel, lineno)
                if key not in annotation:
                    continue
                code_occurrences.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "classification": annotation[key],
                        "code": line.strip(),
                    }
                )

    # Physical fin positions and hinge axes from the real CAD assembly.
    asm = json.loads(ASSEMBLY_JSON.read_text(encoding="utf-8"))
    fin_geometry_rows = []
    for surf in asm["control_surfaces"]:
        a = np.asarray(surf["hinge_line"][0], dtype=float)
        b = np.asarray(surf["hinge_line"][1], dtype=float)
        d = b - a
        axis = d / np.linalg.norm(d)
        mid = 0.5 * (a + b)
        y_side = "right(+y)" if mid[1] > 0 else "left(-y)"
        z_side = "down(+z)" if mid[2] > 0 else "up(-z)"
        fin_geometry_rows.append(
            {
                "fin": surf["name"].replace("fin_", "fin"),
                "source_tag": surf.get("source_tag"),
                "hinge_mid_x_B_m": float(mid[0]),
                "hinge_mid_y_B_m": float(mid[1]),
                "hinge_mid_z_B_m": float(mid[2]),
                "quadrant_B": f"{y_side}/{z_side}",
                "hinge_axis_x_B": float(axis[0]),
                "hinge_axis_y_B": float(axis[1]),
                "hinge_axis_z_B": float(axis[2]),
                "positive_rotation_definition": "right-hand around hinge_line A->B, as implemented by deflect_stl.py",
                "delta_source": "DELTA_TABLE_V5",
            }
        )

    # ---------------- Write tables ----------------
    write_csv(
        HERE / "task1_1_longitudinal.csv",
        ["V_mps", "alpha_deg", "CL", "CD", "Cm", "L_D", "table_source", "v_status", "beta_status", "delta_range", "anchor_condition"],
        longitudinal_rows,
    )
    write_csv(
        HERE / "task1_1_speed_sensitivity.csv",
        ["alpha_deg", "CL_V10", "CL_V15", "CL_V20", "CL_max_abs_diff", "CL_div_CL_span_V15",
         "CD_V10", "CD_V15", "CD_V20", "CD_max_abs_diff", "CD_max_rel_vs_V15",
         "table_source", "v_status", "beta_status", "delta_range", "anchor_condition"],
        speed_rows,
    )
    write_csv(
        HERE / "task1_1_lateral_derivatives.csv",
        ["V_mps", "CY_beta_reg_all5_per_rad", "CY_beta_reg_pos_per_rad",
         "CY_beta_reg_neg_per_rad", "CY_beta_cd5_per_rad", "CY_beta_cd2p5_per_rad",
         "table_source", "v_status", "beta_status", "delta_range", "anchor_condition"],
        lateral_derivative_rows,
    )
    write_csv(
        HERE / "task1_1_lateral_acceleration.csv",
        ["V_mps", "beta_deg", "CY", "a_y_signed_mps2", "a_y_mag_mps2", "a_y_mag_G",
         "table_source", "v_status", "beta_status", "delta_range", "anchor_condition"],
        lateral_rows,
    )
    write_csv(
        HERE / "task1_2_trajectories.csv",
        list(traj_rows[0].keys()),
        traj_rows,
    )
    write_csv(
        HERE / "task1_2_instant_upper_bound.csv",
        list(instant_rows[0].keys()),
        instant_rows,
    )
    write_csv(
        HERE / "task1_2_nominal_v17_theta36p1.csv",
        list(nominal_rows[0].keys()),
        nominal_rows,
    )
    write_csv(
        HERE / "task1_2_nominal_fine_scan.csv",
        list(nominal_fine_rows[0].keys()),
        nominal_fine_rows,
    )
    write_csv(
        HERE / "task1_2_lateral_cases.csv",
        [
            "run_id", "mode", "table_source", "v_status", "beta_status", "delta_range",
            "anchor_condition", "V0_mps", "theta0_deg", "alpha_early_deg", "t_switch_s",
            "T_plane_s", "window", "beta_case", "direction", "s_max_m", "abs_s_max_m",
        ],
        lateral_case_rows,
    )
    write_csv(
        HERE / "task1_2_legacy_reference.csv",
        [
            "table_source", "v_status", "beta_status", "delta_range", "anchor_condition",
            "V0_mps", "theta0_deg", "alpha_early_deg", "t_switch_s", "reached_plane",
            "hit_window", "T_plane_s", "z_at_D_m", "V_at_D_mps", "z_max_m",
        ],
        legacy_summary_rows,
    )
    write_csv(
        HERE / "task1_3_cg_scan.csv",
        [
            "x_com_m", "V_mps", "Cm_alpha_reg_per_rad", "Cm_alpha_cd5_per_rad",
            "Cn_beta_reg_per_rad", "Cn_beta_cd5_per_rad", "Cn_beta_cd2p5_per_rad",
            "pitch_static_stable", "yaw_static_stable", "table_source", "v_status",
            "beta_status", "delta_range", "anchor_condition",
        ],
        cg_scan_rows,
    )
    write_csv(
        HERE / "task1_3_cg_anchors.csv",
        [
            "x_com_m", "V_mps", "Cm_alpha_reg_per_rad", "Cm_alpha_cd5_per_rad",
            "Cn_beta_reg_per_rad", "Cn_beta_cd5_per_rad", "Cn_beta_cd2p5_per_rad",
            "pitch_static_stable", "yaw_static_stable", "pitch_static_margin_fraction_Lref",
            "table_source", "v_status", "beta_status", "delta_range", "anchor_condition",
        ],
        cg_anchor_rows,
    )
    write_csv(
        HERE / "task1_3_trim.csv",
        list(trim_rows[0].keys()),
        trim_rows,
    )
    write_csv(
        HERE / "task1_4_delta_alignment.csv",
        [
            "x_com_m", "fin", "delta_deg", "dCl", "dCm", "dCn", "table_source",
            "v_status", "beta_status", "delta_range", "anchor_condition", "delta_source",
        ],
        delta_matrix_rows,
    )
    write_csv(
        HERE / "task1_4_damp_call_audit.csv",
        ["file", "line", "classification", "code"],
        code_occurrences,
    )
    write_csv(
        HERE / "task1_4_fin_geometry.csv",
        list(fin_geometry_rows[0].keys()),
        fin_geometry_rows,
    )

    # ---------------- summary JSON ----------------
    def best_summary(rows):
        b = best_by_time(rows)
        return compact_best(b)

    summary = {
        "unit_tests": {
            "moment_shift_ref0_com005_force_up": sign_test,
            "current_table_moment_ref": moment_ref_text,
            "mass_properties_com_B": mass_com,
            "d0_main_vs_delta_lookup_fallback_max_abs_diff": d0_max_diff,
        },
        "task1_1": {
            "longitudinal": longitudinal_summary,
            "speed_sensitivity": speed_summary,
            "lateral_derivatives": lateral_derivative_rows,
            "lateral_acceleration": lateral_rows,
        },
        "task1_2": {
            "count_main_trajectories": len(traj_rows),
            "count_reached_plane": len(traj_reached),
            "count_hit_window": len(traj_hit),
            "best_reached_any": best_summary(traj_reached),
            "best_hit_any": best_summary(traj_hit),
            "best_hit_in_table_v": best_summary(traj_in_hit),
            "best_hit_extrap_v": best_summary(traj_extrap_hit),
            "best_hit_v0_le20": best_summary(traj_v0_le20_hit),
            "best_hit_v0_gt20": best_summary(traj_v0_gt20_hit),
            "best_reached_v0_gt20": best_summary(traj_v0_gt20_reached),
            "nominal_v17_theta36p1": {
                "count_spec_grid": len(nominal_rows),
                "count_hit": len(nominal_hit),
                "best_hit": best_summary(nominal_hit),
                "best_hit_in_table_v": best_summary(nominal_in_table_hit),
                "fine_scan_count": len(nominal_fine_rows),
                "fine_scan_hit_count": len(nominal_fine_hit),
                "fine_scan_best_hit": best_summary(nominal_fine_hit),
                "fine_scan_best_in_table_v": best_summary(nominal_fine_in_table_hit),
            },
            "instant_upper_bound_samples": instant_rows,
            "legacy_reference_count": len(legacy_summary_rows),
            "legacy_reference_best_hit": best_by_time(
                [r for r in legacy_summary_rows if r["hit_window"]]
            ),
        },
        "task1_3": {
            "neutral_points": neutral_points,
            "cg_anchors": cg_anchor_rows,
            "trim": trim_rows,
            "d0_coeffs": d0_coeff,
            "d0_max_diff_vs_delta_lookup_fallback": d0_max_diff,
            "delta_matrix_at_anchors": delta_matrix_json,
        },
        "task1_4": {
            "damp_code_audit": code_occurrences,
            "fin_geometry": fin_geometry_rows,
            "damp_meta_void_marker_present": "VOID_SOURCE_20261205" in json.loads(
                DAMP_JSON.read_text(encoding="utf-8")
            ).get("meta", {}),
        },
    }
    with open(HERE / "module1_summary.json", "w", encoding="utf-8") as f:
        json.dump(sanitize_json(summary), f, ensure_ascii=False, indent=2, allow_nan=False)

    print("wrote", HERE / "module1_summary.json")
    print("task1.2 main traj", len(traj_rows), "reached", len(traj_reached), "hit", len(traj_hit))
    print("best hit", best_summary(traj_hit))
    print("neutral", neutral_points)
    for row in cg_anchor_rows:
        if row["V_mps"] == 20.0:
            print("cg anchor", row["x_com_m"], row["Cm_alpha_reg_per_rad"], row["Cn_beta_reg_per_rad"])
    print("trim rows:")
    for r in trim_rows:
        print(
            r["x_com_m"], r["mode"], r["delta_limit_deg"],
            r["dCm_max_up"], r["dCm_max_down"],
            r["alpha_trim_max_pos_deg"], r["alpha_trim_max_neg_deg"],
        )


if __name__ == "__main__":
    main()
