#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""part_bbox.py — LBM 几何目录各零件包围盒 + readdir 处理顺序 + 与指定零件包围盒棱柱的重叠分析 (2026-12-05)
背景: FluidX3D voxelize_mesh 内核对"射线棱柱内已标固体且速度相同"的格子会清除 (运动物体重体素化逻辑);
      全静止多零件装配里, 后处理的零件会抹掉先前零件落在其棱柱内的格子 → 用包围盒重叠 + 处理顺序定位
用法: python3 part_bbox.py <GEOM_DIR> [target_part]     射线轴 = 包围盒±2格容差后横截面最小的轴 (同 lbm.cpp 逻辑)
"""
import os, struct, sys

geom = sys.argv[1].rstrip('/')
target = sys.argv[2] if len(sys.argv) > 2 else 'fin_2'
CPM = 220.0 / 0.2386   # 格/米 (nx220 口径; 只影响 ±2 格容差的换算)

def bbox(p):
    with open(p, 'rb') as f:
        f.read(80)
        n = struct.unpack('<I', f.read(4))[0]
        xs, ys, zs = [], [], []
        for _ in range(n):
            d = f.read(50)
            for i in range(3):
                x, y, z = struct.unpack('<3f', d[12 + 12 * i:24 + 12 * i])
                xs.append(x); ys.append(y); zs.append(z)
    return n, (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))

order = [f for f in os.listdir(geom) if f.lower().endswith('.stl')]      # readdir 原始顺序
parts = {os.path.splitext(f)[0]: bbox(os.path.join(geom, f)) for f in order}
print('readdir order: ' + ' '.join('%d:%s' % (i, os.path.splitext(f)[0]) for i, f in enumerate(order)))
t = parts[target][1]
print('%s bbox mm: x[%.2f,%.2f] y[%.2f,%.2f] z[%.2f,%.2f] tris=%d' % (
    target, t[0] * 1e3, t[1] * 1e3, t[2] * 1e3, t[3] * 1e3, t[4] * 1e3, t[5] * 1e3, parts[target][0]))
print('--- parts whose ray prism overlaps %s bbox:' % target)
for i, f in enumerate(order):
    nm = os.path.splitext(f)[0]
    if nm == target:
        continue
    b = parts[nm][1]
    tol = 2.0 / CPM
    if not all(b[k] - tol <= t[k + 1] and t[k] - tol <= b[k + 1] for k in (0, 2, 4)):
        continue
    dx, dy, dz = b[1] - b[0], b[3] - b[2], b[5] - b[4]
    v = [(dy + 2 * tol) * (dz + 2 * tol), (dz + 2 * tol) * (dx + 2 * tol), (dx + 2 * tol) * (dy + 2 * tol)]
    rel = 'BEFORE(会被它抹)' if i < order.index(target + '.stl') else 'after(抹不到它)'
    print('  idx=%2d %-10s tris=%5d x[%.1f,%.1f] y[%.1f,%.1f] z[%.1f,%.1f] dims=%.1fx%.1fx%.1f ray_axis=%s  %s' % (
        i, nm, parts[nm][0], b[0] * 1e3, b[1] * 1e3, b[2] * 1e3, b[3] * 1e3, b[4] * 1e3, b[5] * 1e3,
        dx * 1e3, dy * 1e3, dz * 1e3, 'xyz'[v.index(min(v))], rel))
print('--- all parts:')
for f in order:
    nm = os.path.splitext(f)[0]
    b = parts[nm][1]
    print('  %-10s %5d tris  dx=%.1f dy=%.1f dz=%.1f mm' % (nm, parts[nm][0], (b[1] - b[0]) * 1e3, (b[3] - b[2]) * 1e3, (b[5] - b[4]) * 1e3))
