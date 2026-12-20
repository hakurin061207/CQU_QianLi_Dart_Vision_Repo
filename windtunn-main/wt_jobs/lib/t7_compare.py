# -*- coding: utf-8 -*-
"""t7_compare.py — t7 (修复几何 LBM, nx440) 与 RANS 同点对比 (2026-12-05, evt_144/145 口径). 冒烟测试工具, 非 LBM 去留判决.
口径 (异源工位 evt_145 核定):
- B 系 x前/y右/z下 (openfoam/airframe-sweep/post_process.py L9); 升力向上 = −z 方向.
- 风轴投影: CL = (fx·sinα − fz·cosα)/qS,  CD = −(fx·cosα + fz·sinα)/qS   [fx·sinα 项不可漏, fx 为阻塞巨值时 naive −fz/qS 失真]
- 力矩口径 (evt_149 终审定案): **t7 数据用旧内核跑的, CSV= T_true−c×F (N1 力矩 bug 活体) → t7 力矩须 +c×F 修正**
  (本工具 v2 曾按 evt_145 的"直取 ty"结论去掉了修正——那个结论被 evt_148/149 推翻; t7 本身已作废, 力矩列仅供考古)。
  t8 起内核已直修 (object_torque 传 solid_com), t8_compare 直取 ty 无需平移。
- 换算: lu_per_m = NX/0.2386, qbar = 0.5·rho_lu·V_lbm², S_lu = S_REF·lu_per_m², L_lu = L_REF·lu_per_m (aero_table.csv 头).
- 域 (setup.cpp L78-96): Ny=Nz=round(Nx·120/220); cpm=Nx/0.2386 → 弹长=域长 100%; 六面 TYPE_E=固定速度盒 (非远场).
"""
import csv, io, math, os

ROOT = r'D:\WindTunnelSuite'
SUM = os.path.join(ROOT, 'wt_jobs', 'tmp', 't7_minival_summary.csv')
MASTER = os.path.join(ROOT, 'wt_jobs', 'collect', 'master_1205.csv')
NX, V_LBM, RHO_LU, DART_LEN = 440.0, 0.05, 1.0, 0.2386
S_REF, L_REF = 0.010306121, 0.1146
NY = round(NX * 120.0 / 220.0)
LU_PER_M = NX / DART_LEN
QBAR = 0.5 * RHO_LU * V_LBM ** 2
QS = QBAR * S_REF * LU_PER_M ** 2
QSL = QS * L_REF * LU_PER_M
A_DOM = NY * float(NY)
FLUX_DOM = RHO_LU * V_LBM ** 2 * A_DOM

lbm = {}
for r in csv.DictReader(io.open(SUM, encoding='utf-8')):
    lbm[float(r['alpha'])] = {k: float(r[k]) for k in ('fx', 'fy', 'fz', 'tx', 'ty', 'tz')}
rans = {}
for ln in io.open(MASTER, encoding='utf-8'):
    f = ln.strip().split(',')
    if len(f) != 12:
        continue
    try:
        V, a, b = float(f[0]), float(f[1]), float(f[2])
    except ValueError:
        continue
    if abs(V - 20) < 1e-6 and abs(b) < 1e-6 and a in (0.0, 5.0, 10.0, 15.0) and all(float(x) == 0 for x in f[3:6]):
        rans[a] = [float(x) for x in f[6:12]]   # CL CD Cm CY Cl Cn

print('domain %dx%dx%d lu (%.1fx%.1f mm)  A_dom=%.0f lu^2  rho*V^2*A_dom=%.1f lu  q*A=%.1f lu' % (
    NX, NY, NY, NY / LU_PER_M * 1e3, NY / LU_PER_M * 1e3, A_DOM, FLUX_DOM, 0.5 * FLUX_DOM))
print('dart: len=%.0f lu (%.0f%% Nx)  span=%.0f lu (%.0f%% Ny)  qS=%.2f  qSL=%.0f' % (
    DART_LEN * LU_PER_M, 100.0, L_REF * LU_PER_M, 100.0 * L_REF * LU_PER_M / NY, QS, QSL))
print()
print('a    | RANS CL    CD     Cm     | LBM 风轴 CL     CD   Cm(COM直取) | naive -fz/qS | |fx|/通量')
for a in sorted(lbm):
    d = lbm[a]
    s_, c_ = math.sin(math.radians(a)), math.cos(math.radians(a))
    CL = (d['fx'] * s_ - d['fz'] * c_) / QS
    CD = -(d['fx'] * c_ + d['fz'] * s_) / QS
    Cm = d['ty'] / QSL
    naive = -d['fz'] / QS
    r = rans.get(a)
    rs = '%7.3f %6.3f %6.3f' % (r[0], r[1], r[2]) if r else '(无行)            '
    print('%4.0f | %s | %7.3f %7.2f %10.3f | %7.3f      | %6.2f' % (a, rs, CL, CD, Cm, naive, -d['fx'] / FLUX_DOM))
if 0.0 in lbm:
    d = lbm[0.0]
    fscale = max(abs(d['fx']), 1.0)
    print('α=0 力矩道 (对称条件下应≈0): tx=%.0f ty=%.0f tz=%.0f  (|·|/|fx|=%.3f/%.0f/%.0f) → 阻塞伪力矩 (压在域角), 不可比' % (
        d['tx'], d['ty'], d['tz'], abs(d['tx']) / fscale, abs(d['ty']) / fscale, abs(d['tz']) / fscale))
print()
if 0.0 in lbm and 5.0 in lbm:
    def cl_lbm(a):
        d = lbm[a]; s_, c_ = math.sin(math.radians(a)), math.cos(math.radians(a))
        return (d['fx'] * s_ - d['fz'] * c_) / QS
    if 0.0 in rans and 5.0 in rans:
        print('dCL/da(0-5): RANS %.2f /rad   LBM(风轴) %.2f /rad   (比值 %.1f)' % (
            (rans[5.0][0] - rans[0.0][0]) / math.radians(5), (cl_lbm(5.0) - cl_lbm(0.0)) / math.radians(5),
            (cl_lbm(5.0) - cl_lbm(0.0)) / max(1e-9, (rans[5.0][0] - rans[0.0][0]))))
    if 5.0 in lbm and 15.0 in lbm:
        print('dCL/da(5-15): LBM(风轴) %.2f /rad' % ((cl_lbm(15.0) - cl_lbm(5.0)) / math.radians(10)))
    if 0.0 in rans and 5.0 in rans:
        print('dCm/da(0-5): RANS %+.3f /rad   LBM: 不可比 (ty 为阻塞伪力矩, α=0 也不为零)' % (
            (rans[5.0][2] - rans[0.0][2]) / math.radians(5)))
