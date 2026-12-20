#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Joint sweep of initial speed, mass and centre of gravity.

Reads the aerodynamic tables in windtunn-main without modifying them.  Writes
all generated files to this directory.
"""

from __future__ import annotations

import csv
import json
import math
from itertools import product
from pathlib import Path

import numpy as np
from scipy.optimize import linprog


HERE = Path(__file__).resolve().parent
MODULE_DIR = HERE.parent
PROJECT_ROOT = HERE.parents[1]
WIND = PROJECT_ROOT / "windtunn-main"
AERO_DIR = WIND / "guidance_sim" / "aero"
MAIN_CSV = AERO_DIR / "aero_table.csv"
LEGACY_CSV = AERO_DIR / "aero_table_t0_546_legacy.csv"
DELTA_CSV = AERO_DIR / "delta_table_v5.csv"

COEFFS = ("CL", "CD", "Cm", "CY", "Cl", "Cn")
G = 9.81
RHO = 1.225
S_REF = 0.010306121
L_REF = 0.1146
D_PLANE = 25.23
Z0 = 1.0
Z_TARGET = 1.0
HIT_HALF_HEIGHT = 0.30
DT = 0.002
T_MAX = 6.0
T_RAMP = 0.15
THETA0_DEG = 36.1

MASS_CENTER_KG = 0.1833
MASS_MIN_KG = 0.1633
MASS_MAX_KG = 0.2033
V_MIN_MPS = 20.0
V_MAX_MPS = 25.0
CG_MIN_M = 0.037
CG_MAX_M = 0.045


def cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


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
                rows.append([float(x) for x in s.split(",")])
        self.meta = meta
        self.rows = np.asarray(rows, dtype=float)
        self.V = sorted(set(self.rows[:, 0]))
        self.alpha = sorted(set(self.rows[:, 1]))
        self.beta = sorted(set(self.rows[:, 2]))
        self.V_index = {v: i for i, v in enumerate(self.V)}
        self.a_index = {a: i for i, a in enumerate(self.alpha)}
        self.b_index = {b: i for i, b in enumerate(self.beta)}
        self.grid = np.full(
            (len(self.V), len(self.alpha), len(self.beta), 6), np.nan
        )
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
                    c += (
                        wv0
                        * wa0
                        * wb0
                        * self.grid[i + dv, j + da, k + db, :]
                    )
        return {name: float(c[n]) for n, name in enumerate(COEFFS)}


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
        self.S_ref = S_REF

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


def build_slice(table, beta, coeff_indices=(0, 1)):
    vmin, vmax = min(table.V), max(table.V)
    amin, amax = min(table.alpha), max(table.alpha)
    vs = np.arange(vmin, vmax + 1e-9, 0.05)
    aa = np.arange(amin, amax + 1e-9, 0.25)
    grid = np.zeros((len(vs), len(aa), len(coeff_indices)))
    k = table.b_index[beta]
    for i, v in enumerate(vs):
        iv, wv = loc(table.V, v)
        for j, a in enumerate(aa):
            ja, wa = loc(table.alpha, a)
            val = np.zeros(6)
            for dv, wv0 in ((0, 1 - wv), (1, wv)):
                for da, wa0 in ((0, 1 - wa), (1, wa)):
                    val += wv0 * wa0 * table.grid[iv + dv, ja + da, k, :]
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


def shift_coeff_by_x(coeff_ref, force_unit, x_com):
    dm_unit = np.cross(
        np.array([-x_com, 0.0, 0.0]), np.asarray(force_unit, dtype=float)
    )
    return np.asarray(coeff_ref, dtype=float) + dm_unit / L_REF


class HybridAero:
    """Use the new table up to V=20 and the corrected old table above V=20."""

    def __init__(self, main_slice, legacy_slice):
        self.main = main_slice
        self.legacy = legacy_slice

    def classify(self, V, alpha):
        if V > V_MAX_MPS + 1e-9 or V < 10.0 - 1e-9:
            out = True
        elif V > 20.0 + 1e-9:
            out = not (-15.0 - 1e-9 <= alpha <= 15.0 + 1e-9)
        else:
            out = not (-30.0 - 1e-9 <= alpha <= 30.0 + 1e-9)
        used_old = V > 20.0 + 1e-9
        source = "LEGACY_546" if used_old else "MAIN_935"
        return used_old, out, source

    def eval(self, V, alpha):
        used_old, out, source = self.classify(V, alpha)
        c = self.legacy.eval(V, alpha) if used_old else self.main.eval(V, alpha)
        return float(c[0]), float(c[1]), used_old, out, source

    def eval_batch(self, V, alpha):
        cl_m, cd_m = eval_uniform_vec(self.main, V, alpha)
        cl_l, cd_l = eval_uniform_vec(self.legacy, V, alpha)
        used_old = V > 20.0 + 1e-9
        cl = np.where(used_old, cl_l, cl_m)
        cd = np.where(used_old, cd_l, cd_m)
        out_v = (V < 10.0 - 1e-9) | (V > 25.0 + 1e-9)
        out_alpha_old = used_old & (
            (alpha < -15.0 - 1e-9) | (alpha > 15.0 + 1e-9)
        )
        out_alpha_new = (~used_old) & (
            (alpha < -30.0 - 1e-9) | (alpha > 30.0 + 1e-9)
        )
        return cl, cd, used_old, out_v | out_alpha_old | out_alpha_new


def eval_uniform_vec(sl, V, alpha):
    vc = np.clip(V, sl.vmin, sl.vmax)
    ac = np.clip(alpha, sl.amin, sl.amax)
    fi = (vc - sl.vmin) / sl.dv
    fj = (ac - sl.amin) / sl.da
    i = np.clip(np.floor(fi).astype(int), 0, sl.nv - 2)
    j = np.clip(np.floor(fj).astype(int), 0, sl.na - 2)
    ti = fi - i
    tj = fj - j
    g = sl.grid
    c = (
        (1.0 - ti)[:, None] * (1.0 - tj)[:, None] * g[i, j]
        + ti[:, None] * (1.0 - tj)[:, None] * g[i + 1, j]
        + (1.0 - ti)[:, None] * tj[:, None] * g[i, j + 1]
        + ti[:, None] * tj[:, None] * g[i + 1, j + 1]
    )
    return c[:, 0], c[:, 1]


def alpha_schedule(t, alpha_early, alpha_late, t_switch):
    if t <= T_RAMP:
        return float(alpha_early * t / T_RAMP)
    if t <= t_switch:
        return float(alpha_early)
    if t <= t_switch + T_RAMP:
        return float(
            alpha_early
            + (alpha_late - alpha_early) * (t - t_switch) / T_RAMP
        )
    return float(alpha_late)


def alpha_schedule_vec(t, alpha_early, alpha_late, t_switch):
    return np.where(
        t <= T_RAMP,
        alpha_early * t / T_RAMP,
        np.where(
            t <= t_switch,
            alpha_early,
            np.where(
                t <= t_switch + T_RAMP,
                alpha_early
                + (alpha_late - alpha_early)
                * (t - t_switch)
                / T_RAMP,
                alpha_late,
            ),
        ),
    )


def simulate_batch(V0, mass, alpha_early, alpha_late, t_switch, aero):
    V0 = np.asarray(V0, dtype=float)
    mass = np.asarray(mass, dtype=float)
    alpha_early = np.asarray(alpha_early, dtype=float)
    alpha_late = np.asarray(alpha_late, dtype=float)
    t_switch = np.asarray(t_switch, dtype=float)
    n = len(V0)

    gamma0 = math.radians(THETA0_DEG)
    x = np.zeros(n, dtype=float)
    z = np.full(n, Z0, dtype=float)
    vx = V0 * math.cos(gamma0)
    vz = V0 * math.sin(gamma0)

    used_old = np.zeros(n, dtype=bool)
    used_main = np.zeros(n, dtype=bool)
    out_of_range = np.zeros(n, dtype=bool)
    event_code = np.zeros(n, dtype=np.int8)  # 1 plane, 2 ground
    event_time = np.full(n, np.nan, dtype=float)
    event_x = np.full(n, np.nan, dtype=float)
    event_z = np.full(n, np.nan, dtype=float)
    event_vx = np.full(n, np.nan, dtype=float)
    event_vz = np.full(n, np.nan, dtype=float)
    vmin = V0.copy()
    vmax = V0.copy()
    zmax = np.full(n, Z0, dtype=float)

    def mark(V, alpha, active_mask):
        _, _, old, oor = aero.eval_batch(V, alpha)
        used_old[active_mask] |= old[active_mask]
        used_main[active_mask] |= (~old)[active_mask]
        out_of_range[active_mask] |= oor[active_mask]

    mark(V0, np.zeros(n), np.ones(n, dtype=bool))

    def deriv_vec(tt, xx, zz, vxx, vzz):
        V = np.hypot(vxx, vzz)
        gamma = np.arctan2(vzz, vxx)
        alpha = alpha_schedule_vec(tt, alpha_early, alpha_late, t_switch)
        CL, CD, old, oor = aero.eval_batch(V, alpha)
        qS = 0.5 * RHO * V * V * S_REF
        lift = qS * CL
        drag = qS * CD
        ax = (-drag * np.cos(gamma) - lift * np.sin(gamma)) / mass
        az = (-drag * np.sin(gamma) + lift * np.cos(gamma)) / mass - G
        return (
            np.column_stack([vxx, vzz, ax, az]),
            V,
            old,
            oor,
        )

    t = 0.0
    active = np.ones(n, dtype=bool)
    while t < T_MAX - 1e-12 and np.any(active):
        state = np.column_stack([x, z, vx, vz])
        k1, v1, o1, r1 = deriv_vec(t, x, z, vx, vz)
        k2, v2, o2, r2 = deriv_vec(
            t + 0.5 * DT,
            x + 0.5 * DT * k1[:, 0],
            z + 0.5 * DT * k1[:, 1],
            vx + 0.5 * DT * k1[:, 2],
            vz + 0.5 * DT * k1[:, 3],
        )
        k3, v3, o3, r3 = deriv_vec(
            t + 0.5 * DT,
            x + 0.5 * DT * k2[:, 0],
            z + 0.5 * DT * k2[:, 1],
            vx + 0.5 * DT * k2[:, 2],
            vz + 0.5 * DT * k2[:, 3],
        )
        k4, v4, o4, r4 = deriv_vec(
            t + DT,
            x + DT * k3[:, 0],
            z + DT * k3[:, 1],
            vx + DT * k3[:, 2],
            vz + DT * k3[:, 3],
        )
        new_state = state + (DT / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
        used_old[active] |= (o1 | o2 | o3 | o4)[active]
        used_main[active] |= ((~o1) | (~o2) | (~o3) | (~o4))[active]
        out_of_range[active] |= (r1 | r2 | r3 | r4)[active]
        vmin[active] = np.minimum.reduce(
            [vmin[active], v1[active], v2[active], v3[active], v4[active]]
        )
        vmax[active] = np.maximum.reduce(
            [vmax[active], v1[active], v2[active], v3[active], v4[active]]
        )

        x0, z0 = x, z
        x1, z1 = new_state[:, 0], new_state[:, 1]
        dx = x1 - x0
        dz = z1 - z0
        plane = active & (x0 < D_PLANE) & (x1 >= D_PLANE) & (np.abs(dx) > 1e-15)
        ground = active & (z0 > 0.0) & (z1 <= 0.0) & (np.abs(dz) > 1e-15)
        tau = np.full(n, np.nan)
        etype = np.zeros(n, dtype=np.int8)
        tau_p = np.full(n, np.nan)
        tau_g = np.full(n, np.nan)
        tau_p[plane] = (D_PLANE - x0[plane]) / dx[plane]
        tau_g[ground] = (0.0 - z0[ground]) / dz[ground]
        only_plane = plane & ~ground
        only_ground = ground & ~plane
        both = plane & ground
        ground_first = both & (tau_g <= tau_p)
        plane_first = both & ~ground_first
        tau[only_plane] = tau_p[only_plane]
        etype[only_plane] = 1
        tau[only_ground] = tau_g[only_ground]
        etype[only_ground] = 2
        tau[plane_first] = tau_p[plane_first]
        etype[plane_first] = 1
        tau[ground_first] = tau_g[ground_first]
        etype[ground_first] = 2
        tau = np.clip(tau, 0.0, 1.0)
        has_event = etype != 0

        ev_state = state + np.nan_to_num(tau)[:, None] * (new_state - state)
        ev_t = t + np.nan_to_num(tau) * DT
        ev_V = np.hypot(ev_state[:, 2], ev_state[:, 3])
        vmin[has_event] = np.minimum(vmin[has_event], ev_V[has_event])
        vmax[has_event] = np.maximum(vmax[has_event], ev_V[has_event])
        zmax[has_event] = np.maximum(zmax[has_event], ev_state[has_event, 1])

        event_code[has_event] = etype[has_event]
        event_time[has_event] = ev_t[has_event]
        event_x[has_event] = ev_state[has_event, 0]
        event_z[has_event] = ev_state[has_event, 1]
        event_vx[has_event] = ev_state[has_event, 2]
        event_vz[has_event] = ev_state[has_event, 3]

        advance = active & ~has_event
        x[advance] = new_state[advance, 0]
        z[advance] = new_state[advance, 1]
        vx[advance] = new_state[advance, 2]
        vz[advance] = new_state[advance, 3]
        V_adv = np.hypot(vx, vz)
        vmin[advance] = np.minimum(vmin[advance], V_adv[advance])
        vmax[advance] = np.maximum(vmax[advance], V_adv[advance])
        zmax[advance] = np.maximum(zmax[advance], z[advance])
        active &= ~has_event
        t += DT

    reached = event_code == 1
    V_at_D = np.hypot(event_vx, event_vz)
    gamma_at_D = np.degrees(np.arctan2(event_vz, event_vx))
    T_plane = np.where(reached, event_time, np.nan)
    z_at_D = np.where(reached, event_z, np.nan)
    V_at_D = np.where(reached, V_at_D, np.nan)
    gamma_at_D = np.where(reached, gamma_at_D, np.nan)
    hit_window = reached & (z_at_D >= 0.8 - 1e-12) & (z_at_D <= 1.3 + 1e-12)

    source_sequence = np.where(
        used_old & used_main,
        "MAIN_BELOW20__LEGACY_ABOVE20",
        np.where(used_old, "LEGACY_ONLY", "MAIN_ONLY"),
    )
    return {
        "reached_plane": reached,
        "hit_window": hit_window,
        "T_plane_s": T_plane,
        "z_at_D_m": z_at_D,
        "V_at_D_mps": V_at_D,
        "gamma_at_D_deg": gamma_at_D,
        "z_max_m": zmax,
        "V_min_mps": vmin,
        "V_max_mps": vmax,
        "used_legacy_table": used_old,
        "used_new_table": used_main,
        "used_out_of_range_data": out_of_range,
        "source_sequence": source_sequence,
    }


def integrate_trajectory(
    V0,
    mass,
    alpha_early,
    alpha_late,
    t_switch,
    aero,
):
    gamma0 = math.radians(THETA0_DEG)
    state = np.array(
        [0.0, Z0, V0 * math.cos(gamma0), V0 * math.sin(gamma0)],
        dtype=float,
    )
    flags = {"used_old": False, "used_main": False, "out": False}

    def mark(V, alpha):
        used_old, out, source = aero.classify(V, alpha)
        if used_old:
            flags["used_old"] = True
        else:
            flags["used_main"] = True
        if out:
            flags["out"] = True

    def deriv(tt, yy):
        _, _, vx, vz = yy
        V = math.hypot(vx, vz)
        gamma = math.atan2(vz, vx)
        alpha = alpha_schedule(tt, alpha_early, alpha_late, t_switch)
        CL, CD, used_old, out, _ = aero.eval(V, alpha)
        if used_old:
            flags["used_old"] = True
        else:
            flags["used_main"] = True
        if out:
            flags["out"] = True
        qS = 0.5 * RHO * V * V * S_REF
        lift = qS * CL
        drag = qS * CD
        ax = (-drag * math.cos(gamma) - lift * math.sin(gamma)) / mass
        az = (-drag * math.sin(gamma) + lift * math.cos(gamma)) / mass - G
        return np.array([vx, vz, ax, az], dtype=float)

    t = 0.0
    times = [0.0]
    states = [state.copy()]
    V_hist = [V0]
    mark(V0, 0.0)
    event = None
    event_time = float("nan")
    event_state = None

    while t < T_MAX - 1e-12:
        k1 = deriv(t, state)
        k2 = deriv(t + 0.5 * DT, state + 0.5 * DT * k1)
        k3 = deriv(t + 0.5 * DT, state + 0.5 * DT * k2)
        k4 = deriv(t + DT, state + DT * k3)
        new_state = state + (DT / 6.0) * (k1 + 2 * k2 + 2 * k3 + k4)
        x0, z0 = state[0], state[1]
        x1, z1 = new_state[0], new_state[1]
        taus = []
        if x0 < D_PLANE <= x1 and abs(x1 - x0) > 1e-15:
            taus.append(((D_PLANE - x0) / (x1 - x0), "plane"))
        if z0 > 0.0 >= z1 and abs(z1 - z0) > 1e-15:
            taus.append(((0.0 - z0) / (z1 - z0), "ground"))
        if taus:
            tau, event = min(taus, key=lambda item: item[0])
            tau = float(np.clip(tau, 0.0, 1.0))
            event_state = state + tau * (new_state - state)
            event_time = t + tau * DT
            V_event = float(math.hypot(event_state[2], event_state[3]))
            mark(V_event, alpha_schedule(event_time, alpha_early, alpha_late, t_switch))
            times.append(event_time)
            states.append(event_state.copy())
            V_hist.append(V_event)
            break
        state = new_state
        t += DT
        V_now = float(math.hypot(state[2], state[3]))
        mark(V_now, alpha_schedule(t, alpha_early, alpha_late, t_switch))
        times.append(t)
        states.append(state.copy())
        V_hist.append(V_now)

    st = np.asarray(states)
    vv = np.asarray(V_hist)
    reached = event == "plane"
    if reached:
        z_at_D = float(event_state[1])
        V_at_D = float(math.hypot(event_state[2], event_state[3]))
        gamma_at_D = float(
            math.degrees(math.atan2(event_state[3], event_state[2]))
        )
        T_plane = float(event_time)
    else:
        z_at_D = float("nan")
        V_at_D = float("nan")
        gamma_at_D = float("nan")
        T_plane = float("nan")

    hit_window = bool(
        reached
        and Z_TARGET - HIT_HALF_HEIGHT <= z_at_D <= Z_TARGET + HIT_HALF_HEIGHT
    )
    if flags["used_old"] and flags["used_main"]:
        source_sequence = "MAIN_BELOW20__LEGACY_ABOVE20"
    elif flags["used_old"]:
        source_sequence = "LEGACY_ONLY"
    else:
        source_sequence = "MAIN_ONLY"
    return {
        "V0_mps": float(V0),
        "mass_kg": float(mass),
        "alpha_early_deg": float(alpha_early),
        "alpha_late_deg": float(alpha_late),
        "t_switch_s": float(t_switch),
        "reached_plane": bool(reached),
        "hit_window": hit_window,
        "T_plane_s": T_plane,
        "z_at_D_m": z_at_D,
        "V_at_D_mps": V_at_D,
        "gamma_at_D_deg": gamma_at_D,
        "z_max_m": float(np.max(st[:, 1])),
        "V_min_mps": float(np.min(vv)),
        "V_max_mps": float(np.max(vv)),
        "used_legacy_table": bool(flags["used_old"]),
        "used_new_table": bool(flags["used_main"]),
        "used_out_of_range_data": bool(flags["out"]),
        "source_sequence": source_sequence,
        "times": np.asarray(times, dtype=float),
        "states": st,
        "V_hist": vv,
    }


def load_delta_rows():
    rows = []
    with open(DELTA_CSV, encoding="utf-8-sig") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("tag,"):
                continue
            p = s.split(",")
            rows.append(
                {
                    "tag": p[0],
                    "fins": [float(v) for v in p[1:5]],
                    "V": float(p[5]),
                    "alpha": float(p[6]),
                    "beta": float(p[7]),
                    "coeffs": [float(v) for v in p[8:14]],
                }
            )
    return rows


def optimize_delta(anchors, x_com, mode, direction):
    best = None
    for signs in product((1, -1), repeat=4):
        cols = []
        for fin_i, sign in enumerate(signs, start=1):
            a = anchors[fin_i]["+" if sign > 0 else "-"]
            cols.append(shift_coeff_by_x(a["dC_ref"], a["dF_unit"], x_com))
        C = np.asarray(cols)
        cvec = C[:, 1]
        obj = -direction * cvec
        A_ub = None
        b_ub = None
        if mode == "PURE_PITCH":
            clv = C[:, 0]
            cnv = C[:, 2]
            A_ub = np.vstack([clv, -clv, cnv, -cnv])
            b_ub = np.full(4, 1e-4)
        res = linprog(
            obj,
            A_ub=A_ub,
            b_ub=b_ub,
            bounds=[(0.0, 1.0)] * 4,
            method="highs",
        )
        if not res.success:
            continue
        y = np.clip(res.x, 0.0, 1.0)
        dc = y @ C
        val = direction * float(dc[1])
        if best is None or val > best["value"]:
            best = {
                "value": val,
                "dCm": float(dc[1]),
                "dCl": float(dc[0]),
                "dCn": float(dc[2]),
                "deltas_deg": [
                    signs[i] * 10.0 * float(y[i]) for i in range(4)
                ],
            }
    return best


def build_trim_capability(main_table):
    d0 = main_table.coeffs(20.0, 0.0, 0.0)
    d0_f = force_unit_B(0.0, 0.0, d0["CL"], d0["CD"], d0["CY"])
    d0_m = np.array([d0["Cl"], d0["Cm"], d0["Cn"]])
    anchors = {}
    for row in load_delta_rows():
        nz = [(i + 1, v) for i, v in enumerate(row["fins"]) if abs(v) > 1e-9]
        if len(nz) != 1 or abs(abs(nz[0][1]) - 10.0) > 1e-9:
            continue
        fin_i, ang = nz[0]
        dr = row["coeffs"]
        dc = np.array([dr[4], dr[2], dr[5]], dtype=float) - d0_m
        ctot = {name: dr[i] for i, name in enumerate(COEFFS)}
        ftot = force_unit_B(0.0, 0.0, ctot["CL"], ctot["CD"], ctot["CY"])
        df_unit = ftot - d0_f
        anchors.setdefault(fin_i, {})["+" if ang > 0 else "-"] = {
            "dC_ref": dc,
            "dF_unit": df_unit,
        }

    dense_alpha = np.arange(-30.0, 30.0 + 1e-9, 0.05)
    base = []
    for a in dense_alpha:
        c = main_table.coeffs(20.0, float(a), 0.0)
        f_unit = force_unit_B(float(a), 0.0, c["CL"], c["CD"], c["CY"])
        base.append(
            (
                float(a),
                np.array([c["Cl"], c["Cm"], c["Cn"]]),
                f_unit,
            )
        )

    cg_values = [round(CG_MIN_M + 0.001 * i, 6) for i in range(9)]
    cap = {"d0": d0, "anchors": anchors, "by_cg": {}}
    for x_com in cg_values:
        cm_curve = np.asarray(
            [
                shift_coeff_by_x(m, f, x_com)[1]
                for _, m, f in base
            ],
            dtype=float,
        )
        item = {"x_com_m": x_com, "alpha_dense": dense_alpha, "cm": cm_curve}
        for mode in ("PURE_PITCH", "MAX_PITCH"):
            up = optimize_delta(anchors, x_com, mode, +1)
            dn = optimize_delta(anchors, x_com, mode, -1)
            dmax = up["dCm"]
            dmin = dn["dCm"]
            feasible = (cm_curve + dmax >= -1e-10) & (cm_curve + dmin <= 1e-10)
            pos = dense_alpha[feasible & (dense_alpha >= 0.0)]
            neg = dense_alpha[feasible & (dense_alpha <= 0.0)]
            item[mode] = {
                "up": up,
                "down": dn,
                "dCm_min": dmin,
                "dCm_max": dmax,
                "alpha_min_deg": float(np.min(neg)) if len(neg) else None,
                "alpha_max_deg": float(np.max(pos)) if len(pos) else None,
            }
        cap["by_cg"][x_com] = item
    return cap


def trim_alphas_feasible(cap_item, mode, alpha_values):
    cm_curve = cap_item["cm"]
    dense = cap_item["alpha_dense"]
    dmin = cap_item[mode]["dCm_min"]
    dmax = cap_item[mode]["dCm_max"]
    for alpha in alpha_values:
        cm = float(np.interp(alpha, dense, cm_curve))
        if cm + dmax < -1e-8 or cm + dmin > 1e-8:
            return False
    return True


def trim_margin_deg(cap_item, mode, alpha_values):
    env_min = cap_item[mode]["alpha_min_deg"]
    env_max = cap_item[mode]["alpha_max_deg"]
    if env_min is None or env_max is None:
        return float("-inf")
    req_min = min(alpha_values)
    req_max = max(alpha_values)
    return float(min(env_max - req_max, req_min - env_min))


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def clean_json(value):
    if isinstance(value, dict):
        return {str(k): clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(v) for v in value]
    if isinstance(value, (np.floating, float)):
        v = float(value)
        return v if math.isfinite(v) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def main():
    main_table = Table(MAIN_CSV)
    legacy_table = Table(LEGACY_CSV)
    main_slice = build_slice(main_table, 0.0)
    legacy_slice = build_slice(legacy_table, 0.0)
    aero = HybridAero(main_slice, legacy_slice)
    cap = build_trim_capability(main_table)
    cg_values = sorted(cap["by_cg"])

    def run_grid(V_GRID, MASS_GRID, AE_GRID, AL_GRID, TS_GRID):
        V0g, massg, aeg, alg, tsg = np.meshgrid(
            V_GRID, MASS_GRID, AE_GRID, AL_GRID, TS_GRID, indexing="ij"
        )
        V0v = V0g.ravel()
        massv = massg.ravel()
        aev = aeg.ravel()
        alv = alg.ravel()
        tsv = tsg.ravel()
        batch = simulate_batch(V0v, massv, aev, alv, tsv, aero)
        records = []
        for i in range(len(V0v)):
            rec = {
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
            records.append(rec)
        return records

    V_GRID = [20.0, 21.0, 22.0, 23.0, 24.0, 25.0]
    MASS_GRID = [round(0.1633 + 0.005 * i, 4) for i in range(9)]
    AE_GRID = [-15.0, -10.0, -5.0, 0.0, 5.0, 10.0, 15.0]
    AL_GRID = [-15.0, -11.0, -7.0, -3.0, 0.0]
    TS_GRID = [0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4]
    coarse_records = run_grid(
        V_GRID, MASS_GRID, AE_GRID, AL_GRID, TS_GRID
    )

    # Local fine grid around the only feasible region found by the coarse scan.
    V_FINE = [20.0, 20.1, 20.2, 20.3, 20.4]
    MASS_FINE = [
        round(0.1633 + 0.002 * i, 4) for i in range(21)
    ]
    AE_FINE = [-10.5, -10.0, -9.5, -9.0]
    AL_FINE = [
        -12.0,
        -11.5,
        -10.5,
        -10.0,
        -7.0,
    ]
    TS_FINE = [round(0.2 + 0.1 * i, 2) for i in range(9)]
    fine_records = run_grid(
        V_FINE, MASS_FINE, AE_FINE, AL_FINE, TS_FINE
    )

    unique_records = {}
    for rec in coarse_records + fine_records:
        key = (
            round(rec["V0_mps"], 4),
            round(rec["mass_g"], 2),
            round(rec["alpha_early_deg"], 3),
            round(rec["alpha_late_deg"], 3),
            round(rec["t_switch_s"], 4),
        )
        unique_records[key] = rec
    records = list(unique_records.values())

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
        for x_com in cg_values:
            item = cap["by_cg"][x_com]
            pure_ok = trim_alphas_feasible(
                item, "PURE_PITCH", alpha_required
            )
            coupled_ok = trim_alphas_feasible(
                item, "MAX_PITCH", alpha_required
            )
            pure_margin = trim_margin_deg(
                item, "PURE_PITCH", alpha_required
            )
            coupled_margin = trim_margin_deg(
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

    def best_per_trajectory(rows, condition):
        grouped = {}
        for row in rows:
            if not condition(row):
                continue
            key = (
                row["初速度_mps"],
                row["质量_g"],
                row["前段攻角_deg"],
                row["后段攻角_deg"],
                row["攻角切换时刻_s"],
            )
            grouped.setdefault(key, []).append(row)
        chosen = []
        for group in grouped.values():
            # Prefer the largest +x_com that still trims: more static margin.
            chosen.append(max(group, key=lambda r: r["重心_mm"]))
        chosen.sort(
            key=lambda r: (
                -r["飞行时间_s"],
                abs(r["靶平面高度_m"] - 1.0),
            )
        )
        return chosen

    pure_unique = best_per_trajectory(
        hit_rows, lambda r: r["有效纯俯仰方案"]
    )
    coupled_unique = best_per_trajectory(
        hit_rows, lambda r: r["有效耦合方案"]
    )
    pure_robust = best_per_trajectory(
        hit_rows,
        lambda r: r["有效纯俯仰方案"]
        and 0.90 <= r["靶平面高度_m"] <= 1.20,
    )
    coupled_robust = best_per_trajectory(
        hit_rows,
        lambda r: r["有效耦合方案"]
        and 0.90 <= r["靶平面高度_m"] <= 1.20,
    )
    pure_safe = best_per_trajectory(
        hit_rows,
        lambda r: r["有效纯俯仰方案"]
        and r["纯俯仰攻角余量_deg"] >= 0.5
        and 0.85 <= r["靶平面高度_m"] <= 1.25,
    )
    coupled_safe = best_per_trajectory(
        hit_rows,
        lambda r: r["有效耦合方案"]
        and r["耦合攻角余量_deg"] >= 0.5
        and 0.85 <= r["靶平面高度_m"] <= 1.25,
    )
    pure_old = best_per_trajectory(
        hit_rows,
        lambda r: r["有效纯俯仰方案"] and r["是否使用旧表"],
    )
    coupled_old = best_per_trajectory(
        hit_rows,
        lambda r: r["有效耦合方案"] and r["是否使用旧表"],
    )

    def best_by_mass(rows):
        out = {}
        for row in rows:
            m = row["质量_g"]
            if m not in out:
                out[m] = row
        return [out[k] for k in sorted(out)]

    pure_by_mass = best_by_mass(pure_unique)
    coupled_by_mass = best_by_mass(coupled_unique)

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
    traj_rows = []
    for tr in records:
        traj_rows.append(
            {
                "V0_mps": tr["V0_mps"],
                "mass_g": tr["mass_g"],
                "alpha_early_deg": tr["alpha_early_deg"],
                "alpha_late_deg": tr["alpha_late_deg"],
                "t_switch_s": tr["t_switch_s"],
                "reached_plane": tr["reached_plane"],
                "hit_window": tr["hit_window"],
                "z_at_D_m": tr["z_at_D_m"],
                "T_plane_s": tr["T_plane_s"],
                "V_at_D_mps": tr["V_at_D_mps"],
                "V_min_mps": tr["V_min_mps"],
                "V_max_mps": tr["V_max_mps"],
                "used_legacy_table": tr["used_legacy_table"],
                "used_out_of_range_data": tr["used_out_of_range_data"],
                "source_sequence": tr["source_sequence"],
            }
        )
    write_csv(HERE / "模块2_全量轨迹.csv", traj_fields, traj_rows)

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
    write_csv(MODULE_DIR / "模块2_扫参总表.csv", table_fields, hit_rows)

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
    ):
        for row in rows:
            key = (
                tag,
                row["初速度_mps"],
                row["质量_g"],
                row["重心_mm"],
                row["前段攻角_deg"],
                row["后段攻角_deg"],
                row["攻角切换时刻_s"],
            )
            if key in seen:
                continue
            seen.add(key)
            item = dict(row)
            item["推荐类别"] = tag
            recommended.append(item)
    rec_fields = ["推荐类别"] + table_fields
    write_csv(HERE / "模块2_推荐候选.csv", rec_fields, recommended)

    trim_rows = []
    for x_com in cg_values:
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
    write_csv(
        HERE / "模块2_重心配平能力.csv",
        list(trim_rows[0].keys()),
        trim_rows,
    )

    def validate_candidate(row):
        if row is None:
            return None
        scalar = integrate_trajectory(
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
            "批量计算": {
                "z_at_D_m": row["靶平面高度_m"],
                "T_plane_s": row["飞行时间_s"],
                "V_min_mps": row["最低速度_mps"],
                "used_legacy_table": row["是否使用旧表"],
                "used_out_of_range_data": row["是否使用超出范围数据"],
            },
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
    }
    with open(HERE / "模块2_标量复算验证.json", "w", encoding="utf-8") as f:
        json.dump(
            clean_json(scalar_validation),
            f,
            ensure_ascii=False,
            indent=2,
        )

    summary = {
        "parameters": {
            "theta0_deg": THETA0_DEG,
            "D_plane_m": D_PLANE,
            "target_height_range_m": [0.8, 1.3],
            "mass_range_kg": [MASS_MIN_KG, MASS_MAX_KG],
            "cg_range_m": [CG_MIN_M, CG_MAX_M],
            "coarse_grid": {
                "V0_mps": V_GRID,
                "mass_kg": MASS_GRID,
                "alpha_early_deg": AE_GRID,
                "alpha_late_deg": AL_GRID,
                "t_switch_s": TS_GRID,
            },
            "fine_grid": {
                "V0_mps": V_FINE,
                "mass_kg": MASS_FINE,
                "alpha_early_deg": AE_FINE,
                "alpha_late_deg": AL_FINE,
                "t_switch_s": TS_FINE,
            },
            "blend_rule": (
                "V<=20 uses MAIN_935 (V10-20); V>20 uses corrected "
                "LEGACY_546 (V20-25)"
            ),
        },
        "counts": {
            "coarse_trajectories": len(coarse_records),
            "fine_trajectories": len(fine_records),
            "unique_trajectories": len(records),
            "trajectories_hit_window": sum(
                r["hit_window"] for r in records
            ),
            "candidate_rows_in_table": len(hit_rows),
            "valid_pure_trajectories": len(pure_unique),
            "valid_coupled_trajectories": len(coupled_unique),
            "pure_trajectories_reaching_2p4s": sum(
                r["飞行时间_s"] >= 2.4 for r in pure_unique
            ),
            "coupled_trajectories_reaching_2p4s": sum(
                r["飞行时间_s"] >= 2.4 for r in coupled_unique
            ),
        },
        "trim_envelopes": trim_rows,
        "best_pure": clean_json(pure_unique[:20]),
        "best_pure_robust": clean_json(pure_robust[:20]),
        "best_coupled": clean_json(coupled_unique[:20]),
        "best_coupled_robust": clean_json(coupled_robust[:20]),
        "best_pure_safe": clean_json(pure_safe[:20]),
        "best_coupled_safe": clean_json(coupled_safe[:20]),
        "best_pure_with_old_table": clean_json(pure_old[:20]),
        "best_coupled_with_old_table": clean_json(coupled_old[:20]),
        "best_pure_by_mass": clean_json(pure_by_mass),
        "best_coupled_by_mass": clean_json(coupled_by_mass),
        "scalar_validation": clean_json(scalar_validation),
    }
    with open(HERE / "模块2_摘要.json", "w", encoding="utf-8") as f:
        json.dump(clean_json(summary), f, ensure_ascii=False, indent=2)

    print(json.dumps(clean_json(summary["counts"]), ensure_ascii=False, indent=2))
    print("best pure:")
    for r in pure_unique[:5]:
        print(r)
    print("best coupled:")
    for r in coupled_unique[:5]:
        print(r)


if __name__ == "__main__":
    main()
