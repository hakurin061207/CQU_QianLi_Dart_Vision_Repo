#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""part_centroid.py — 几何目录全部零件 STL 的体积加权限体积质心 (mm), 用于核对 LBM 修复后打印的 SOLID_COM
用法: python3 part_centroid.py <GEOM_DIR>
有向四面体法: V_i = (a·(b×c))/6, 质心贡献 = V_i*(a+b+c)/4 ; 多零件按体积加权求和
"""
import glob, os, struct, sys

geom = sys.argv[1].rstrip('/')
tot_v = 0.0; cx = cy = cz = 0.0
for p in sorted(glob.glob(os.path.join(geom, '*.stl'))):
    with open(p, 'rb') as f:
        f.read(80)
        n = struct.unpack('<I', f.read(4))[0]
        v = 0.0; mx = my = mz = 0.0
        for _ in range(n):
            d = f.read(50)
            a, b, c = [struct.unpack('<3f', d[12 + 12 * i:24 + 12 * i]) for i in range(3)]
            vv = (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
            v += vv
            mx += vv * (a[0] + b[0] + c[0]) / 4.0
            my += vv * (a[1] + b[1] + c[1]) / 4.0
            mz += vv * (a[2] + b[2] + c[2]) / 4.0
    tot_v += v; cx += mx; cy += my; cz += mz
    if len(sys.argv) > 2 and sys.argv[2] == 'all':   # 逐件: 用于与 LBM VOXDBG 逐件核对 (体素化保真度)
        cpm = 220.0 / 0.2386
        print('PART %-14s tris=%6d vol_mm3=%9.1f expect_cells(nx220)=%7.0f centroid_mm=(%.3f, %.3f, %.3f)' % (
            os.path.basename(p), n, v * 1e9, v * cpm * cpm * cpm, mx / v * 1e3, my / v * 1e3, mz / v * 1e3))
print('%s: %d parts, total volume %.1f mm^3, volume centroid = (%.3f, %.3f, %.3f) mm' % (
    os.path.basename(geom), len(glob.glob(os.path.join(geom, '*.stl'))), tot_v * 1e9, cx / tot_v * 1e3, cy / tot_v * 1e3, cz / tot_v * 1e3))
