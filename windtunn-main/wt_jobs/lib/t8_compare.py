# -*- coding: utf-8 -*-
"""t8_compare.py — t8 (N4 修复验证集: CPM=1844 DOM_FRAC=0.55 + 对流出口) 与 RANS 同点对比 (2026-12-06).
口径同 t7_compare v2 (evt_145): B系 x前/y右/z下, 风轴 CL=(fx·sinα−fz·cosα)/qS, CD=−(fx·cosα+fz·sinα)/qS,
Cm=ty/(qS·L_lu) 直取 (object_torque 已关于 COM=MOMENT_REF, 不做平移).
t8 与 t7 的差别: lu_per_m = CPM (1844.09, 不再 = NX/0.2386); 域 800×384×384; 出口对流, 边距 45%.
门槛回顾 (t8_queue.sh P0 v2): α=0 |fx|∈(0.5,50), |ty|,|tz|<100 (体素阶梯残余力矩底噪, evt_150).
"""
import csv, io, math, os, sys

ROOT = r'D:\WindTunnelSuite'
SUM = os.path.join(ROOT, 'wt_jobs', 'tmp', 't8_domainfix_summary.csv')
MASTER = os.path.join(ROOT, 'wt_jobs', 'collect', 'master_1205.csv')
CPM, V_LBM, RHO_LU = 1844.09, 0.05, 1.0
DART_LU, SPAN_LU = 0.2386 * CPM, 0.1146 * CPM          # 440.0 / 211.3 lu
DOM_FRAC = 0.55
NX, NY = int(DART_LU / DOM_FRAC + 0.5) & ~1, int(SPAN_LU / DOM_FRAC + 0.5) & ~1
S_REF, L_REF = 0.010306121, 0.1146
QBAR = 0.5 * RHO_LU * V_LBM ** 2
QS = QBAR * S_REF * CPM ** 2
QSL = QS * L_REF * CPM
A_DOM = NY * float(NY)
FLUX_DOM = RHO_LU * V_LBM ** 2 * A_DOM

lbm = {}
if os.path.isfile(SUM):
    for r in csv.DictReader(io.open(SUM, encoding='utf-8')):
        lbm[float(r['alpha'])] = {k: float(r[k]) for k in ('fx', 'fy', 'fz', 'tx', 'ty', 'tz')}
else:
    print('summary not found:', SUM); sys.exit(9)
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
        rans[a] = [float(x) for x in f[6:12]]

print('domain %dx%dx%d lu (%.1fx%.1f mm)  A_dom=%.0f  rho*V^2*A=%.1f  q*A=%.1f' % (
    NX, NY, NY, NY / CPM * 1e3, NY / CPM * 1e3, A_DOM, FLUX_DOM, 0.5 * FLUX_DOM))
print('dart len=%.0f lu (%.0f%% Nx)  span=%.0f lu (%.0f%% Ny)  qS=%.2f  qSL=%.0f' % (
    DART_LU, 100.0 * DART_LU / NX, SPAN_LU, 100.0 * SPAN_LU / NY, QS, QSL))
print()
print('a    | RANS CL    CD     Cm     | LBM 风轴 CL     CD      Cm(COM直取) | |fx|/通量  |ty|/|fx|')
for a in sorted(lbm):
    d = lbm[a]
    s_, c_ = math.sin(math.radians(a)), math.cos(math.radians(a))
    CL = (d['fx'] * s_ - d['fz'] * c_) / QS
    CD = -(d['fx'] * c_ + d['fz'] * s_) / QS
    Cm = d['ty'] / QSL
    r = rans.get(a)
    rs = '%7.3f %6.3f %6.3f' % (r[0], r[1], r[2]) if r else '(无行)            '
    print('%4.0f | %s | %7.3f %7.2f %10.3f | %6.2f    %6.3f' % (
        a, rs, CL, CD, Cm, -d['fx'] / FLUX_DOM, abs(d['ty']) / max(abs(d['fx']), 1e-9)))
if 0.0 in lbm:
    d = lbm[0.0]
    ok = 0.5 <= abs(d['fx']) < 50 and abs(d['ty']) < 100 and abs(d['tz']) < 100
    print('P0 门槛 v2 (α=0): |fx|=%.2f (须 0.5~50)  |ty|=%.2f |tz|=%.2f (须<100: 体素阶梯残余力矩底噪)  → %s' % (
        abs(d['fx']), abs(d['ty']), abs(d['tz']), 'PASS ✓' if ok else 'FAIL ✗'))
print()
def cl_lbm(a):
    d = lbm[a]; s_, c_ = math.sin(math.radians(a)), math.cos(math.radians(a))
    return (d['fx'] * s_ - d['fz'] * c_) / QS
if 0.0 in lbm and 5.0 in lbm and 0.0 in rans and 5.0 in rans:
    print('dCL/da(0-5): RANS %.2f /rad   LBM %.2f /rad   (比值 %.2f)' % (
        (rans[5.0][0] - rans[0.0][0]) / math.radians(5), (cl_lbm(5.0) - cl_lbm(0.0)) / math.radians(5),
        (cl_lbm(5.0) - cl_lbm(0.0)) / max(1e-9, (rans[5.0][0] - rans[0.0][0]))))
if 5.0 in lbm and 15.0 in lbm:
    print('dCL/da(5-15): LBM %.2f /rad' % ((cl_lbm(15.0) - cl_lbm(5.0)) / math.radians(10)))
