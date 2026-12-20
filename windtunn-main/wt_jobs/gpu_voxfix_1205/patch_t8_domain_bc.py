# -*- coding: utf-8 -*-
"""patch_t8_domain_bc.py — t8 补丁: N4 域修复三件套 @ setup.cpp (2026-12-06, evt_146; 边界语义经侦察工位核定)
①域边距: 新几何路径 CPM(分辨率 lu/m, 默认 1844.09) + DOM_FRAC(占域边比例, 默认 0.55) → 800×384×384 ≈118M 格
①b cpm 解耦: cpm 不再 = Nx/0.2386 (旧行为仅在显式 NX env 时保留, t5/t7 可复现)
②BC 对流出口: 每 500 步把 x=1 平面宏观量拷到 x=0 面。依据 (侦察 evt_147 备案):
   - TYPE_E 每步按格子存的 u/rho 重建 f (kernel.cpp:1485-1492/1576/1603) → 只需换 u/rho
   - parallel_for 是主机多线程、操作主机缓冲 (utilities.hpp:84-93, lbm.hpp:386) — 不是 GPU 内核;
     设备侧 u/rho 不随流更新 (UPDATE_FIELDS 未开), 必须先 read_from_device (自动 enqueue update_fields,
     lbm.hpp:390-392) 拿新鲜值, 拷完必须 write_to_device (run() 只在 initialize 上传) — OSC 内核同构 (setup.cpp:210-213)
   - 拷 f 不可行: fi 是 device-only 私有数组 + Esoteric-Pull 奇偶交换 (lbm.hpp:38, kernel.cpp:1329)
③防线: 边界 TYPE_E 旗标不再覆盖 TYPE_S (侦察提醒 L175 无条件覆盖是隐患)
用法: py -3 patch_t8_domain_bc.py  (对同目录 setup.cpp 原地打补丁, 断言保护)
"""
import io, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, 'setup.cpp')
s = io.open(P, encoding='utf-8').read()

def rep(a, b, what):
    global s
    assert s.count(a) == 1, '%s: anchor x%d' % (what, s.count(a))
    s = s.replace(a, b)
    print('patched:', what)

# ---- ①域几何: NX 旧路径保留, 新路径 CPM+DOM_FRAC
rep(u'''	const char* nx_env = getenv("NX");
	const uint Nx = nx_env ? (uint)atoi(nx_env) : 220u;
	const uint Ny = (uint)((float)Nx*120.0f/220.0f + 0.5f);
	const uint Nz = Ny;''',
    u'''	const char* nx_env = getenv("NX");
	// t8 (2026-12-06, evt_145/146 N4 fix): legacy NX path keeps the old geometry (t5/t7 reproduction).
	// New path: CPM = resolution (lu per meter; dart length 0.2386 m -> 0.2386*CPM cells),
	// DOM_FRAC = fraction of each domain edge occupied by the dart feature (length/span),
	// so the wake gets real margins (dart length was 100% of Nx before = N4 blockage defect).
	const float dom_frac = getenv("DOM_FRAC") ? (float)atof(getenv("DOM_FRAC")) : 0.55f;
	const float cpm_env  = getenv("CPM")      ? (float)atof(getenv("CPM"))      : 1844.09f;
	const uint Nx = nx_env ? (uint)atoi(nx_env) : (uint)(0.2386f*cpm_env/dom_frac + 0.5f) & ~1u;
	const uint Ny = nx_env ? (uint)((float)Nx*120.0f/220.0f + 0.5f) : (uint)(0.1146f*cpm_env/dom_frac + 0.5f) & ~1u;
	const uint Nz = Ny;''', 'domain geometry')

# ---- ①b cpm 解耦
rep(u'	const float  cpm = Nx/0.2386f;',
    u'	const float  cpm = nx_env ? Nx/0.2386f : cpm_env; // t8: resolution no longer bound to domain length', 'cpm decouple')

# ---- ③防线: TYPE_E 不覆盖固体
rep(u'		if(x==0u||x==Nx-1u||y==0u||y==Ny-1u||z==0u||z==Nz-1u) lbm.flags[n] = TYPE_E;',
    u'		if((x==0u||x==Nx-1u||y==0u||y==Ny-1u||z==0u||z==Nz-1u) && (lbm.flags[n]&TYPE_S)==0u) lbm.flags[n] = TYPE_E; // t8: never overwrite solids', 'TYPE_E guard')

# ---- ②BC: 对流出口 (主机通道, 与 OSC 入口刷新同构)
rep(u'''	for (uint t=0u; t<STEPS; t+=SAMPLE) {
		lbm.run(SAMPLE);''',
    u'''	for (uint t=0u; t<STEPS; t+=SAMPLE) {
		lbm.run(SAMPLE);
		{ // t8 (2026-12-06, evt_145/146): advective outlet — x=0 face macroscopics follow the x=1 plane;
		  // TYPE_E rebuilds f from stored u/rho EVERY step (kernel.cpp:1576/1603) so the wake leaves
		  // instead of being pinned at U (old behavior: fixed-velocity box = fake farfield, |fx| 4.5x flux).
		  // parallel_for is host threads on host buffers (utilities.hpp:84) -> read_from_device FIRST
		  // (auto-enqueues update_fields, lbm.hpp:390) and write_to_device AFTER (run() uploads only at init).
			lbm.u.read_from_device();
			lbm.rho.read_from_device();
			const ulong face = (ulong)Ny*(ulong)Nz;
			parallel_for(face, [&](ulong n) {
				const ulong n0 = (ulong)Nx*n, nb = n0 + 1ul; // layout n = x + Nx*(y + Ny*z)
				if ((lbm.flags[n0]&TYPE_S) != 0u) return;
				lbm.u.x[n0] = lbm.u.x[nb]; lbm.u.y[n0] = lbm.u.y[nb]; lbm.u.z[n0] = lbm.u.z[nb];
				lbm.rho[n0] = lbm.rho[nb];
			});
			lbm.u.write_to_device();
			lbm.rho.write_to_device();
		}''', 'advective outlet')

# ---- 日志: PHASE0 行带新口径 (审计证据)
rep(u'''printf("==== PHASE0 v4asm GEOM=%s parts=%u fins=%u steps=%u NX=%u''',
    u'''printf("==== PHASE0 v4asm GEOM=%s parts=%u fins=%u steps=%u NX=%u DOM=%.2f CPM=%.0f''', 'PHASE0 fmt')
old_args = 'STEPS, Nx, nu_lbm, V_lbm, alpha_deg, beta_deg, (unsigned long long)seed);'
assert s.count(old_args) == 1, 'PHASE0 args x%d' % s.count(old_args)
s = s.replace(old_args, 'STEPS, Nx, dom_frac, cpm_env, nu_lbm, V_lbm, alpha_deg, beta_deg, (unsigned long long)seed);')
print('patched: PHASE0 args')

io.open(P, 'w', encoding='utf-8', newline='\n').write(s)
print('setup.cpp t8 patched OK ->', P)
