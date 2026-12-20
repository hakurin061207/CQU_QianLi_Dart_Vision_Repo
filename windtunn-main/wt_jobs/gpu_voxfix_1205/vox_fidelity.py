#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vox_fidelity.py — 逐零件体素化保真度核对: LBM VOXDBG (solid 格数/质心) vs STL (体积→期望格数/质心)
用法 (在 FluidX3D bin/ 下): python3 vox_fidelity.py <voxdbg_union.log> <stl_parts.txt> [NX=220]
"""
import re, sys
NX = float(sys.argv[3]) if len(sys.argv) > 3 else 220.0

stl = {}
for ln in open(sys.argv[2], encoding='utf-8', errors='replace'):
    m = re.match(r'PART (\S+)\s+tris=\s*(\d+)\s+vol_mm3=\s*(-?[\d.]+)\s+expect_cells\(nx220\)=\s*(-?[\d.]+)\s+centroid_mm=(.*)', ln)
    if not m:
        continue
    stl[m.group(1).replace('.stl', '')] = (float(m.group(3)), float(m.group(4)), m.group(5).strip())

print('%-10s %6s %7s %6s  %-26s %-26s %s' % ('part', 'voxel', 'expect', 'ratio', 'voxel_centroid_mm', 'stl_centroid_mm', 'dx_mm'))
rows = []
for ln in open(sys.argv[1], encoding='utf-8', errors='replace'):
    m = re.match(r'VOXDBG part=(\S+)\.stl solid=(\d+) centroid_mm=\(([^)]*)\) union=(\d+)', ln)
    if not m:
        continue
    nm, ns, cen, nu = m.group(1), int(m.group(2)), [float(x) for x in m.group(3).split(',')], int(m.group(4))
    vol, exp, scen = stl[nm]
    exp *= (NX / 220.0) ** 3
    sc = [float(x) for x in scen.strip('()').split(',')]
    rows.append((nm, ns, exp, cen, sc, nu))
    print('%-10s %6d %7.0f %6.2f  (%7.2f,%7.2f,%7.2f)  (%7.2f,%7.2f,%7.2f)  %+6.2f' % (
        nm, ns, exp, ns / exp if exp else 0, cen[0], cen[1], cen[2], sc[0], sc[1], sc[2], cen[0] - sc[0]))
tv = sum(r[1] for r in rows); te = sum(r[2] for r in rows)
vx = sum(r[1] * r[3][0] for r in rows) / tv; sx = sum(r[2] * r[4][0] for r in rows) / te
print('TOTAL voxel=%d expect=%.0f ratio=%.3f | x-centroid voxel=%.2f mm vs stl=%.2f mm' % (tv, te, tv / te, vx, sx))
lo = [r for r in rows if r[2] and r[1] / r[2] < 0.85]
print('parts with voxel/expect < 0.85: ' + ', '.join('%s(%.2f, dx=%+.2f)' % (r[0], r[1] / r[2], r[3][0] - r[4][0]) for r in lo))
