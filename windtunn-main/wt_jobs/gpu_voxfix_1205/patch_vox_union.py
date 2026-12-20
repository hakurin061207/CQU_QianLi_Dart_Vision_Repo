#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_vox_union.py — setup.cpp 多零件体素化修复: 逐件体素化 + 主机侧并集 (2026-12-05)
根因: FluidX3D voxelize_mesh 内核会把射线上"已标固体且速度相同"的格子清掉 (为运动物体重体素化设计);
      全静止多零件装配里, 后处理的零件会抹掉先前零件落在其包围盒棱柱内的格子。
      11-10 v4asm 起 LBM 镖体实为残缺几何 — nx220 实测各件单独体素化之和 97261 格, 累积仅 64990 格;
      body_07 (尾段结构, 包围盒 ±54mm) 抹掉其前处理的 body_06/17/19/21 与 fin_2 (fin_2 是唯一排在它之前的舵)。
修复: 每件体素化前把设备标志位还原为初始标志位 (不含任何零件) → 内核无可抹之物; 体素化后回读 OR 进主机累加器;
      结束后主机标志位 = 并集, 走原 TYPE_X 标注流程。
开关: VOX_LEGACY=1 复现旧行为 (残缺几何, 供 A/B); VOX_DEBUG=1 打印逐件计数。
用法: 在 ~/fluidx3d_v3/FluidX3D-master 的 setup.cpp.orig_1205 (原始版) 基础上: python3 patch_vox_union.py && make Linux -j14
"""
import io, os, sys

root = os.path.expanduser('~/fluidx3d_v3/FluidX3D-master')
p = os.path.join(root, 'src', 'setup.cpp')
s = io.open(p, encoding='utf-8').read()

if 'vox_union' in s:
    print('ALREADY PATCHED'); sys.exit(0)
assert 'VOXDBG' not in s, '请从 setup.cpp.orig_1205 (原始版) 打补丁, 而不是在插桩版上叠加'

def rep(a, b):
    global s
    assert s.count(a) == 1, ('anchor not unique/missing: %r x%d' % (a[:70], s.count(a)))
    s = s.replace(a, b)

rep('#include <fstream>\n', '#include <fstream>\n#include <vector>\n#include <algorithm>\n')

rep('\tDIR* dir = opendir((get_exe_path()+GEOM).c_str());\n',
    '\t// vox_union (2026-12-05): 多零件静止装配逐件体素化 + 主机侧并集。FluidX3D 的 voxelize_mesh 内核会把射线上\n'
    '\t// "已标固体且速度相同"的格子清掉 (为运动物体重体素化设计); 全静止装配里后处理的零件会抹掉先前零件落在其\n'
    '\t// 包围盒棱柱内的格子 — 11-10 v4asm 起 LBM 镖体实为残缺几何 (nx220: 各件之和 97261 格, 累积仅 64990 格;\n'
    '\t// body_07 抹掉其前的 body_06/17/19/21 与 fin_2)。做法: 每件体素化前把设备标志位还原为初始标志位 (不含任何\n'
    '\t// 零件) → 内核无可抹之物; 体素化后回读 OR 进主机累加器。VOX_LEGACY=1 复现旧行为供 A/B。\n'
    '\tconst bool vox_legacy = getenv("VOX_LEGACY") != nullptr;\n'
    '\tconst bool voxdbg = getenv("VOX_DEBUG") != nullptr;\n'
    '\tulong voxdbg_prev = 0ull;\n'
    '\tstd::vector<uchar> vox_acc, vox_init; // 主机侧: 零件并集 / 初始标志位\n'
    '\tulong vox_union_cells = 0ull; // 调试: 并集累计格数 (只在新增格子时递增)\n'
    '\tDIR* dir = opendir((get_exe_path()+GEOM).c_str());\n')

rep('\t\t\t\tMesh* mesh = read_stl_assembly(get_exe_path()+GEOM+name, center, cpm);\n'
    '\t\t\t\tlbm.flags.write_to_device();\n'
    '\t\t\t\tlbm.voxelize_mesh_on_device(mesh, TYPE_S);\n'
    '\t\t\t\tdelete mesh;\n',
    '\t\t\t\tMesh* mesh = read_stl_assembly(get_exe_path()+GEOM+name, center, cpm);\n'
    '\t\t\t\tif (!vox_legacy) {\n'
    '\t\t\t\t\tif (vox_init.empty()) { // 首件: 记录初始标志位 (边界等, 此时尚无任何零件)\n'
    '\t\t\t\t\t\tlbm.flags.read_from_device();\n'
    '\t\t\t\t\t\tvox_init.assign(&lbm.flags[0ul], &lbm.flags[0ul] + lbm.get_N());\n'
    '\t\t\t\t\t\tvox_acc = vox_init;\n'
    '\t\t\t\t\t} else {\n'
    '\t\t\t\t\t\tstd::copy(vox_init.begin(), vox_init.end(), &lbm.flags[0ul]); // 还原为初始标志位\n'
    '\t\t\t\t\t\tlbm.flags.write_to_device();\n'
    '\t\t\t\t\t}\n'
    '\t\t\t\t} else if (!voxdbg) {\n'
    '\t\t\t\t\tlbm.flags.write_to_device(); // 旧行为保留: voxelize_mesh_on_device 内部先 read_from_device 保持主机与设备同步, 此句是无害的幂等上传 (lbm.cpp:1060)\n'
    '\t\t\t\t}\n'
    '\t\t\t\tlbm.voxelize_mesh_on_device(mesh, TYPE_S);\n'
    '\t\t\t\tdelete mesh;\n'
    '\t\t\t\t{ // 回读统计 (并集路径同时把本件结果 OR 进累加器; 旧路径仅插桩)\n'
    '\t\t\t\t\tlbm.flags.read_from_device();\n'
    '\t\t\t\t\tulong ns = 0ull; double sx = 0.0, sy = 0.0, sz = 0.0;\n'
    '\t\t\t\t\tfor (ulong n = 0ul; n < lbm.get_N(); n++) {\n'
    '\t\t\t\t\t\tif (lbm.flags[n] & TYPE_S) {\n'
    '\t\t\t\t\t\t\tns++;\n'
    '\t\t\t\t\t\t\tconst uint xc = (uint)(n % Nx), yc = (uint)((n / Nx) % Ny), zc = (uint)(n / ((ulong)Nx * Ny));\n'
    '\t\t\t\t\t\t\tsx += (double)xc + 0.5 - center.x; sy += (double)yc + 0.5 - center.y; sz += (double)zc + 0.5 - center.z;\n'
    '\t\t\t\t\t\t\tif (!vox_legacy) { if (!(vox_acc[n] & TYPE_S)) vox_union_cells++; vox_acc[n] |= TYPE_S; }\n'
    '\t\t\t\t\t\t}\n'
    '\t\t\t\t\t}\n'
    '\t\t\t\t\tif (voxdbg) { // 逐件: 本件固体格数 + 体积质心(mm, 相对域心) + 并集累计格数 — 与 STL 体积/质心逐件核对\n'
    '\t\t\t\t\t\tprintf("VOXDBG part=%s solid=%llu centroid_mm=(%.3f, %.3f, %.3f) %s=%llu\\n", name.c_str(), (unsigned long long)ns,\n'
    '\t\t\t\t\t\t\tns ? sx * 1000.0 / (double)ns / (double)cpm : 0.0, ns ? sy * 1000.0 / (double)ns / (double)cpm : 0.0, ns ? sz * 1000.0 / (double)ns / (double)cpm : 0.0,\n'
    '\t\t\t\t\t\t\tvox_legacy ? "solid_on_device" : "union", (unsigned long long)(vox_legacy ? ns : vox_union_cells));\n'
    '\t\t\t\t\t\tif (vox_legacy) voxdbg_prev = ns;\n'
    '\t\t\t\t\t}\n'
    '\t\t\t\t}\n')

rep('\t\tclosedir(dir);\n'
    '\t\tlbm.flags.read_from_device(); // sync host flags before TYPE_X pass below\n',
    '\t\tclosedir(dir);\n'
    '\t\tif (vox_legacy) {\n'
    '\t\t\tlbm.flags.read_from_device(); // sync host flags before TYPE_X pass below (旧行为: 设备侧累积结果)\n'
    '\t\t} else {\n'
    '\t\t\tstd::copy(vox_acc.begin(), vox_acc.end(), &lbm.flags[0ul]); // 主机标志位 = 零件并集\n'
    '\t\t}\n')

rep('\tparallel_for(lbm.get_N(), [&](ulong n) {\n'
    '\t\tif(lbm.flags[n]==TYPE_S) lbm.flags[n] = TYPE_S|TYPE_X; // force summation exact match\n'
    '\t});\n',
    '\tparallel_for(lbm.get_N(), [&](ulong n) {\n'
    '\t\tif(lbm.flags[n]==TYPE_S) lbm.flags[n] = TYPE_S|TYPE_X; // force summation exact match\n'
    '\t});\n'
    '\tif (voxdbg) { ulong ns = 0ull; for (ulong n = 0ul; n < lbm.get_N(); n++) if (lbm.flags[n] & TYPE_S) ns++;\n'
    '\t\tprintf("VOXDBG final host solid_cells=%llu mode=%s\\n", (unsigned long long)ns, vox_legacy ? "LEGACY" : "union"); }\n'
    '\tlbm.flags.write_to_device(); // 把并集 (+TYPE_X) 同步到设备, 使其后的质心/力统计即时有效 (旧行为此处的 SOLID_COM 为 nan)\n')

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('PATCHED', p)
