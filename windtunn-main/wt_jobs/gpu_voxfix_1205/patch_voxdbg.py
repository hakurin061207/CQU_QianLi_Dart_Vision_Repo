#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_voxdbg.py — setup.cpp 体素化诊断插桩 (2026-12-05 fin_2 缺失排查; 幂等, 已打过则跳过)
原流程要点: LBM::voxelize_mesh_on_device 在 !initialized 时内部先 flags.read_from_device() (lbm.cpp:1060-1063),
            主机始终与设备同步 → 循环里的 flags.write_to_device() 是无害的幂等上传, 设备侧逐零件累积。
            第一版插桩错在"每件回读后把主机标志位还原成循环前快照" → 下一轮 write_to_device 把累积结果冲掉 → 计数全错。
            插桩模式跳过该句即与原流程等价。
输出: VOXDBG part=<name> solid_cells_on_device=<累计> delta=<相对上一个零件的增量, 负数=本零件抹掉了先前零件的格子>
      VOXDBG final host solid_cells=<回读后主机侧固体格>
用法: python3 patch_voxdbg.py   (随后 make Linux -j14; 用 VOX_DEBUG=1 运行)
"""
import io, os, sys

root = os.path.expanduser('~/fluidx3d_v3/FluidX3D-master')
p = os.path.join(root, 'src', 'setup.cpp')
s = io.open(p, encoding='utf-8').read()

if 'VOXDBG' in s:
    print('ALREADY PATCHED'); sys.exit(0)

def rep(a, b):
    global s
    assert s.count(a) == 1, ('anchor not unique/missing: %r x%d' % (a[:70], s.count(a)))
    s = s.replace(a, b)

rep('#include <fstream>\n', '#include <fstream>\n#include <vector>\n#include <algorithm>\n')

rep('\tDIR* dir = opendir(',
    '\tconst bool voxdbg = getenv("VOX_DEBUG") != nullptr; // 诊断插桩开关 (2026-12-05)\n'
    '\tulong voxdbg_prev = 0ull;\n'
    '\tDIR* dir = opendir(')

rep('\t\t\t\tlbm.flags.write_to_device();\n\t\t\t\tlbm.voxelize_mesh_on_device(mesh, TYPE_S);\n',
    '\t\t\t\tif (!voxdbg) lbm.flags.write_to_device(); // 插桩模式跳过: 此句在原流程里无害 (内部 read_from_device 保持同步), 插桩回读/还原主机数组后若照跑会冲掉累积结果\n'
    '\t\t\t\tlbm.voxelize_mesh_on_device(mesh, TYPE_S);\n'
    '\t\t\t\tif (voxdbg) { // 回读计设备侧累计固体格 (只读不改)\n'
    '\t\t\t\t\tlbm.flags.read_from_device();\n'
    '\t\t\t\t\tulong ns = 0ull;\n'
    '\t\t\t\t\tfor (ulong n = 0ull; n < lbm.get_N(); n++) if (lbm.flags[n] & TYPE_S) ns++;\n'
    '\t\t\t\t\tprintf("VOXDBG part=%s solid_cells_on_device=%llu delta=%lld\\n", name.c_str(), (unsigned long long)ns, (long long)ns - (long long)voxdbg_prev);\n'
    '\t\t\t\t\tvoxdbg_prev = ns;\n'
    '\t\t\t\t}\n')

rep('\tconst float3 solid_com = lbm.object_center_of_mass(TYPE_S|TYPE_X);\n',
    '\tif (voxdbg) { ulong ns = 0ull; for (ulong n = 0ull; n < lbm.get_N(); n++) if (lbm.flags[n] & TYPE_S) ns++;\n'
    '\t\tprintf("VOXDBG final host solid_cells=%llu\\n", (unsigned long long)ns); } // 回读+TYPE_X 标注后的主机侧固体格\n'
    '\tconst float3 solid_com = lbm.object_center_of_mass(TYPE_S|TYPE_X);\n')

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('PATCHED', p)
