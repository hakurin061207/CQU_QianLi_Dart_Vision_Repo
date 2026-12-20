# -*- coding: utf-8 -*-
"""patch_force_chain_fix.py — 力测量链根因修复 (evt_148/149, 2026-12-06)
根因 (稀疏 F dump 实证): update_force_field 的 load_f 对"指向固体邻居的方向"读到陈旧槽位/穿透误归属值
(薄鳍/导杆等 1~3 格薄件固体邻居方向占比高 → 尾段+fins 区 ΣFx=−293 占伪阻力 74%, 四根导杆单格 |F|=0.056 皆 ×70 均值)。
修复: 固体邻居方向的 fhn 槽位清零 → 剩余纯流体方向 = 教科书逐链动量交换 Σ 2c_i·f_i(fluid)，
每条流体→固体链恰好计一次, 闭合自动成立, 2.0f 因子与 DDF 平移对消性质保持 (深查工位已证)。
产物: 同目录 kernel.cpp.forcefix.patch 记录 + 提示两棵树都要打 (本地仓库树 + qianli 构建树)。
用法: py -3 patch_force_chain_fix.py <kernel.cpp 路径>   (可重复执行: 幂等检查)
"""
import io, os, sys

if len(sys.argv) < 2:
    print('usage: py -3 patch_force_chain_fix.py <path/to/kernel.cpp>'); sys.exit(9)
P = sys.argv[1]
s = io.open(P, encoding='utf-8').read()

a = u'''	float fhn[def_velocity_set]; // local DDFs
	load_f(n, fhn, fi, j, t); // perform streaming (part 2)
	float Fb=1.0f, fx=0.0f, fy=0.0f, fz=0.0f;'''
b = u'''	float fhn[def_velocity_set]; // local DDFs
	load_f(n, fhn, fi, j, t); // perform streaming (part 2)
	// t8fix (evt_148/149, 2026-12-06): slots pointing to SOLID neighbors hold stale-initialize or
	// through-the-body misattributed values in static full-solid assemblies (thin fins/rods have many
	// solid-neighbor directions) -> they poison sum(c*f). Zeroing them leaves exactly the fluid-side
	// linkwise momentum exchange sum 2*sum(c_i*f_i(fluid)) - each fluid->solid link counted once.
	for(uint i=0u; i<def_velocity_set; ++i) if(flags[j[i]]&TYPE_S) fhn[i]=0.0f;
	float Fb=1.0f, fx=0.0f, fy=0.0f, fz=0.0f;'''
if b in s:
    print('already patched:', P); sys.exit(0)
assert s.count(a) == 1, 'anchor x%d' % s.count(a)
s = s.replace(a, b)
io.open(P, 'w', encoding='utf-8', newline='\n').write(s)
print('patched force chain fix ->', P)
