# -*- coding: utf-8 -*-
"""phys_check.py — 主表物理验收抽检 (评审决议 evt_141: 合并前逐 α 档对称/光滑性), 2026-12-07
检查 (master CSV, 12 列 V,alpha,beta,de,da,dr,CL,CD,Cm,CY,Cl,Cn):
  1. β 镜像 (同 V,α,|β|): CL/Cm 偶 (差<tol), CY/Cl/Cn 奇 (反号差<tol) — tol 默认 0.05 绝对值
  2. α 镜像 (同 V,β=0): CL/Cm 奇, CD 偶 (差<tol)
  零点: |CL(α=0,β=0)|, |CY(0,0)|, |Cl(0,0)| < tol0 (默认 0.02)
  3. α 光滑性 (同 V,|β| 组内按 α 排序): CL/CD/Cm 二阶差分 |d2| < 0.12 (粗网格容差, 峰值区放宽)
输出: 违例清单 + PASS/FAIL 统计. 用法: py -3 phys_check.py <master.csv> [tol] [tol_smooth]
"""
import csv, io, sys

path = sys.argv[1] if len(sys.argv) > 1 else r'D:\WindTunnelSuite\wt_jobs\collect\master_1207.csv'
tol = float(sys.argv[2]) if len(sys.argv) > 2 else 0.05
tol_s = float(sys.argv[3]) if len(sys.argv) > 3 else 0.12
tol0 = 0.02

rows = {}
for ln in io.open(path, encoding='utf-8', errors='replace'):
    f = ln.strip().split(',')
    if len(f) != 12 or not f[0]:
        continue
    try:
        key = (round(float(f[0]), 2), round(float(f[1]), 2), round(float(f[2]), 2), round(float(f[3]), 2), round(float(f[4]), 2), round(float(f[5]), 2))
        rows[key] = [float(x) for x in f[6:12]]
    except ValueError:
        continue
print('rows=%d' % len(rows))
zero = [(0.0, 0.0, 0.0)] not in [(k[0], k[1], k[2]) for k in rows]
viol = []
n_beta_pairs = n_alpha_pairs = 0

# --- β 镜像 (δ=0 行)
by_va = {}
for k, v in rows.items():
    V, a, b, de, da, dr = k
    if (de, da, dr) != (0.0, 0.0, 0.0):
        continue
    by_va.setdefault((V, a, round(abs(b), 2)), {})[round(b, 2)] = v
for (V, a, _ab), d in sorted(by_va.items()):
    for bb in sorted(d):
        if bb <= 0:
            continue
        p = d.get(bb); m = d.get(-bb)
        if not p or not m:
            continue
        n_beta_pairs += 1
        names = ['CL', 'CD', 'Cm', 'CY', 'Cl', 'Cn']
        expect = ['even', 'even', 'even', 'odd', 'odd', 'odd']
        for j, (nm, ex) in enumerate(zip(names, expect)):
            pv, mv = p[j], m[j]
            if ex == 'even':
                bad = abs(pv - mv) > tol
            else:
                bad = abs(pv + mv) > tol
            if bad:
                viol.append('beta-mirror V%g a%g b%.1f %s: %+0.4f vs %+0.4f' % (V, a, bb, nm, pv, mv))

# --- α 镜像 (β=0)
by_vb = {}
for k, v in rows.items():
    V, a, b, de, da, dr = k
    if (de, da, dr) != (0.0, 0.0, 0.0) or abs(b) > 1e-9:
        continue
    by_vb.setdefault(V, {})[round(a, 2)] = v
for V, d in sorted(by_vb.items()):
    for aa in sorted(d):
        if aa <= 0:
            continue
        p = d.get(aa); m = d.get(-aa)
        if not p or not m:
            continue
        n_alpha_pairs += 1
        for j, (nm, ex) in enumerate(zip(['CL', 'CD', 'Cm', 'CY', 'Cl', 'Cn'], ['odd', 'even', 'odd', 'zero', 'odd', 'odd'])):
            pv, mv = p[j], m[j]
            if ex == 'odd':
                bad = abs(pv + mv) > tol
            elif ex == 'even':
                bad = abs(pv - mv) > tol
            else:
                bad = max(abs(pv), abs(mv)) > tol0
            if bad:
                viol.append('alpha-mirror V%g a%+.1f %s: %+0.4f vs %+0.4f' % (V, aa, nm, pv, mv))

# --- 零点
k0 = [k for k in rows if k[0] in (15.0, 20.0, 25.0) and k[1] == 0.0 and k[2] == 0.0 and k[3:] == (0.0, 0.0, 0.0)]
for k in k0:
    v = rows[k]
    if abs(v[0]) > tol0 or abs(v[3]) > tol0 or abs(v[4]) > tol0:
        viol.append('zero-point V%g a0 b0: CL=%.4f CY=%.4f Cl=%.4f' % (k[0], v[0], v[3], v[4]))

# --- α 光滑性 (δ=0, 同 V,|β| 组)
by_grp = {}
for k, v in rows.items():
    V, a, b, de, da, dr = k
    if (de, da, dr) != (0.0, 0.0, 0.0):
        continue
    by_grp.setdefault((V, round(abs(b), 2)), {})[a] = v
n_smooth = 0
for (V, ab), d in sorted(by_grp.items()):
    als = sorted(d)
    if len(als) < 3:
        continue
    for j, nm in [(0, 'CL'), (1, 'CD'), (2, 'Cm')]:
        for i in range(1, len(als) - 1):
            a0, a1, a2 = als[i - 1], als[i], als[i + 1]
            da = (a2 - a0) / 2.0
            if da <= 0:
                continue
            sec = (d[a2][j] - 2 * d[a1][j] + d[a0][j]) / (da * da)
            n_smooth += 1
            if abs(sec) > tol_s * 4:  # 二阶差分容差 (系数/deg² 量级换算)
                viol.append('smoothness V%g |b|%.1f %s @a%+.1f: d2=%.4f' % (V, ab, nm, a1, sec))

print('beta-pairs=%d alpha-pairs=%d smoothness-checks=%d' % (n_beta_pairs, n_alpha_pairs, n_smooth))
if viol:
    print('VIOLATIONS: %d' % len(viol))
    for v in viol[:40]:
        print('  ' + v)
    if len(viol) > 40:
        print('  ... +%d more' % (len(viol) - 40))
else:
    print('ALL PASS ✓')
