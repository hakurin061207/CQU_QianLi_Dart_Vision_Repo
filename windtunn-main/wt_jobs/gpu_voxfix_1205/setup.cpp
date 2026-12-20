// setup.cpp — T2 dart LBM transient ( FluidX3D qianli 5070 )
// 11-01 v2 minimal: 上游示例已删(远端 ASCII locale 写中文注释曾截断本文件),
// 只保留 dart 实验。坑防线: ①逐零件体素化(多壳射线奇偶 bug) ②TYPE_X 补标(力求和口径 bug)
// ③体素质心观测 ④SEED 扰动(分支统计)。env: GEOM_DIR STEPS TAG ALPHA BETA NX NU V_LBM SEED
// 11-08 v3 + F4 forced-oscillation dynamic-derivative probe (per setup_osc.hpp.patch design notes).
//   Inflow-vector sinusoidal sweep = equivalent attitude oscillation (quasi-steady, small amplitude).
//   env: OSC_AXIS (0=off -> bit-identical to v2 / 1=pitch Cmq / 2=yaw Cnr / 3=roll Clp),
//        OSC_AMP (deg, default 2), OSC_FREQ (rad per LBM step, default 2pi/500 -> 500 steps/cycle).
//   When OSC active, force SAMPLE goes 500 -> 100 (lock-in: >=5 rows per cycle at 500 steps/cycle).
//   Inlet face (x==0) only is refreshed each sample block with phase (t+SAMPLE) matching the CSV
//   timestamp, so the desktop lock-in regressor aligns fy/M against sin(w*t), cos(w*t) directly.
//   Zero-order-hold note: stepped sinusoid attenuates the fundamental by sinc(w*SAMPLE/2);
//   the extractor divides it back out (0.9355 at w=0.012566, 0.9959 at w=0.0031416).
// 11-10 v4: per-part assembly-space voxelize fix (M3 delta pre-sweep).
//   read_stl_raw (utilities.hpp) hard-codes reposition=true: every part's bbox center is
//   forced onto the grid center AND its longest bbox side is rescaled to `size` cells.
//   With size=cpm all 30 parts stacked mid-grid, blown up ~70x — assembly destroyed.
//   Evidence: d0 vs d1p (fin_1 +10deg, max vertex move 3.55mm = 6.5 cells) ran 50k steps
//   bit-identical; T2/F4 historical data (incl. P0 gate -37.5313) reproduced by this exact
//   stack-of-parts geometry, so it was self-consistent but NOT the real airframe.
//   Fix: read binary STL here, map v_cell = center + cpm*v (cpm = Nx/0.2386 cells/m,
//   B-frame origin = volumetric COM -> grid geometric center), voxelize Mesh directly.
//   No other behavior changed (OSC path, CSV format, env vars untouched).
#include "info.hpp"
#include "lbm.hpp"
#include "setup.hpp"
#include <cstdio>
#include <cstdlib>
#include <cmath>
#include <dirent.h>
#include <sys/stat.h>
#include <fstream>
#include <vector>
#include <algorithm>

static Mesh* read_stl_assembly(const std::string& path, const float3& center, const float cpm) {
	// v4 (11-10): read binary STL into ASSEMBLY space — no per-part recentering, no
	// longest-side rescale. Keeps multi-part coordinates from the B-frame STLs intact.
	std::ifstream file(path, std::ios::in|std::ios::binary|std::ios::ate);
	if (file.fail()) { printf("ERROR: cannot open %s\n", path.c_str()); exit(1); }
	const ulong filesize = (ulong)file.tellg();
	file.seekg(0, std::ios::beg);
	if (filesize < 84ull) { printf("ERROR: %s corrupt (<84B)\n", path.c_str()); exit(1); }
	uchar* data = new uchar[filesize];
	file.read((char*)data, filesize);
	file.close();
	const uint triangle_number = ((uint*)data)[20];
	if (triangle_number == 0u || filesize != 84ull + 50ull*(ulong)triangle_number) {
		printf("ERROR: %s not a valid binary STL (size mismatch)\n", path.c_str()); exit(1);
	}
	Mesh* mesh = new Mesh(triangle_number, center);
	for (uint i=0u; i<triangle_number; i++) {
		const float* td = (float*)(data + 84u + 50u*i);
		mesh->p0[i] = center + cpm*float3(td[3],  td[4],  td[5]);
		mesh->p1[i] = center + cpm*float3(td[6],  td[7],  td[8]);
		mesh->p2[i] = center + cpm*float3(td[9],  td[10], td[11]);
	}
	delete[] data;
	mesh->find_bounds();
	printf("   mesh %-14s tris=%u bbox x[%6.1f,%6.1f] y[%6.1f,%6.1f] z[%6.1f,%6.1f]\n",
	       path.substr(path.rfind('/')+1).c_str(), triangle_number,
	       mesh->pmin.x, mesh->pmax.x, mesh->pmin.y, mesh->pmax.y, mesh->pmin.z, mesh->pmax.z);
	return mesh;
}

void main_setup() { // dart LBM transient (T2) v2 + F4 osc probe (v3) + v4 assembly voxelize fix (11-10)
	const char* geom_env = getenv("GEOM_DIR");
	const std::string GEOM = geom_env ? std::string(geom_env) : std::string("cfd_v4parts/");
	const char* steps_env = getenv("STEPS");
	const uint STEPS = steps_env ? (uint)atoi(steps_env) : 300000u;
	const char* tag_env = getenv("TAG");
	const std::string TAG = tag_env ? std::string(tag_env) : std::string("");
	const char* a_env = getenv("ALPHA");
	const char* b_env = getenv("BETA");
	const float alpha_deg = a_env ? (float)atof(a_env) : 12.5f;
	const float beta_deg = b_env ? (float)atof(b_env) : 0.0f;
	const char* nx_env = getenv("NX");
	// t8 (2026-12-06, evt_145/146 N4 fix): legacy NX path keeps the old geometry (t5/t7 reproduction).
	// New path: CPM = resolution (lu per meter; dart length 0.2386 m -> 0.2386*CPM cells),
	// DOM_FRAC = fraction of each domain edge occupied by the dart feature (length/span),
	// so the wake gets real margins (dart length was 100% of Nx before = N4 blockage defect).
	const float dom_frac = getenv("DOM_FRAC") ? (float)atof(getenv("DOM_FRAC")) : 0.55f;
	const float cpm_env  = getenv("CPM")      ? (float)atof(getenv("CPM"))      : 1844.09f;
	const uint Nx = nx_env ? (uint)atoi(nx_env) : (uint)(0.2386f*cpm_env/dom_frac + 0.5f) & ~1u;
	const uint Ny = nx_env ? (uint)((float)Nx*120.0f/220.0f + 0.5f) : (uint)(0.1146f*cpm_env/dom_frac + 0.5f) & ~1u;
	const uint Nz = Ny;
	const char* nu_env = getenv("NU");
	const float nu_lbm = nu_env ? (float)atof(nu_env) : 0.01f;
	const char* v_env = getenv("V_LBM");
	const float V_lbm = v_env ? (float)atof(v_env) : 0.05f;
	const char* seed_env = getenv("SEED");
	const ulong seed = seed_env ? (ulong)strtoull(seed_env, NULL, 10) : 0ull;
	// F4 forced oscillation (design setup_osc.hpp.patch, merged 11-08; ASCII comments only)
	const char* osc_env = getenv("OSC_AXIS");
	const int   OSC_AXIS = osc_env ? atoi(osc_env) : 0;
	const float OSC_AMP  = (getenv("OSC_AMP") ? (float)atof(getenv("OSC_AMP")) : 2.0f)*3.14159265f/180.0f;
	const float OSC_OMEGA= getenv("OSC_FREQ") ? (float)atof(getenv("OSC_FREQ")) : 0.012566f; // rad/step
	const std::string OUT = get_exe_path()+"out/";
	mkdir(OUT.c_str(), S_IRWXU);
	LBM lbm(Nx, Ny, Nz, nu_lbm);
	const float3 center = float3(0.5f*Nx, 0.5f*Ny, 0.5f*Nz);
	const float  cpm = nx_env ? Nx/0.2386f : cpm_env; // t8: resolution no longer bound to domain length
	// vox_union (2026-12-05): 多零件静止装配逐件体素化 + 主机侧并集。FluidX3D 的 voxelize_mesh 内核会把射线上
	// "已标固体且速度相同"的格子清掉 (为运动物体重体素化设计); 全静止装配里后处理的零件会抹掉先前零件落在其
	// 包围盒棱柱内的格子 — 11-10 v4asm 起 LBM 镖体实为残缺几何 (nx220: 各件之和 97261 格, 累积仅 64990 格;
	// body_07 抹掉其前的 body_06/17/19/21 与 fin_2)。做法: 每件体素化前把设备标志位还原为初始标志位 (不含任何
	// 零件) → 内核无可抹之物; 体素化后回读 OR 进主机累加器。VOX_LEGACY=1 复现旧行为供 A/B。
	const bool vox_legacy = getenv("VOX_LEGACY") != nullptr;
	const bool voxdbg = getenv("VOX_DEBUG") != nullptr;
	ulong voxdbg_prev = 0ull;
	std::vector<uchar> vox_acc, vox_init; // 主机侧: 零件并集 / 初始标志位
	DIR* dir = opendir((get_exe_path()+GEOM).c_str());
	uint n_body_parts = 0u, n_fins = 0u;
	if (dir) {
		struct dirent* e;
		while ((e = readdir(dir))) {
			std::string name(e->d_name);
			if (name.size() > 4 && name.substr(name.size()-4) == ".stl" &&
			    (name.rfind("body_", 0) == 0 || name.rfind("fin_", 0) == 0)) {
				// v4 (11-10): assembly-space voxelize — see header note. voxelize_stl's
				// per-part recenter+rescale destroyed the multi-part assembly.
				Mesh* mesh = read_stl_assembly(get_exe_path()+GEOM+name, center, cpm);
				if (!vox_legacy) {
					if (vox_init.empty()) { // 首件: 记录初始标志位 (边界等, 此时尚无任何零件)
						lbm.flags.read_from_device();
						vox_init.assign(&lbm.flags[0ul], &lbm.flags[0ul] + lbm.get_N());
						vox_acc = vox_init;
					} else {
						std::copy(vox_init.begin(), vox_init.end(), &lbm.flags[0ul]); // 还原为初始标志位
						lbm.flags.write_to_device();
					}
				} else if (!voxdbg) {
					lbm.flags.write_to_device(); // 旧行为保留: voxelize_mesh_on_device 内部先 read_from_device 保持主机与设备同步, 此句是无害的幂等上传 (lbm.cpp:1060)
				}
				lbm.voxelize_mesh_on_device(mesh, TYPE_S);
				delete mesh;
				{ // 回读统计 (并集路径同时把本件结果 OR 进累加器; 旧路径仅插桩)
					lbm.flags.read_from_device();
					ulong ns = 0ull, nu = 0ull; double sx = 0.0, sy = 0.0, sz = 0.0;
					for (ulong n = 0ul; n < lbm.get_N(); n++) {
						if (lbm.flags[n] & TYPE_S) {
							ns++;
							const uint xc = (uint)(n % Nx), yc = (uint)((n / Nx) % Ny), zc = (uint)(n / ((ulong)Nx * Ny));
							sx += (double)xc + 0.5 - center.x; sy += (double)yc + 0.5 - center.y; sz += (double)zc + 0.5 - center.z;
							if (!vox_legacy) { vox_acc[n] |= TYPE_S; nu++; }
						}
					}
					if (voxdbg) { // 逐件: 本件固体格数 + 体积质心(mm, 相对域心) + 并集累计格数 — 与 STL 体积/质心逐件核对
						printf("VOXDBG part=%s solid=%llu centroid_mm=(%.3f, %.3f, %.3f) %s=%llu\n", name.c_str(), (unsigned long long)ns,
							ns ? sx * 1000.0 / (double)ns / (double)cpm : 0.0, ns ? sy * 1000.0 / (double)ns / (double)cpm : 0.0, ns ? sz * 1000.0 / (double)ns / (double)cpm : 0.0,
							vox_legacy ? "solid_on_device" : "union", (unsigned long long)(vox_legacy ? ns : nu));
						if (vox_legacy) voxdbg_prev = ns;
					}
				}
				if (name.rfind("body_", 0) == 0) n_body_parts++; else n_fins++;
			}
		}
		closedir(dir);
		if (vox_legacy) {
			lbm.flags.read_from_device(); // sync host flags before TYPE_X pass below (旧行为: 设备侧累积结果)
		} else {
			std::copy(vox_acc.begin(), vox_acc.end(), &lbm.flags[0ul]); // 主机标志位 = 零件并集
		}
	}
	parallel_for(lbm.get_N(), [&](ulong n) {
		if(lbm.flags[n]==TYPE_S) lbm.flags[n] = TYPE_S|TYPE_X; // force summation exact match
	});
	if (voxdbg) { ulong ns = 0ull; for (ulong n = 0ul; n < lbm.get_N(); n++) if (lbm.flags[n] & TYPE_S) ns++;
		printf("VOXDBG final host solid_cells=%llu mode=%s\n", (unsigned long long)ns, vox_legacy ? "LEGACY" : "union"); }
	lbm.flags.write_to_device(); // 把并集 (+TYPE_X) 同步到设备, 使其后的质心/力统计即时有效 (旧行为此处的 SOLID_COM 为 nan)
	const float3 solid_com = lbm.object_center_of_mass(TYPE_S|TYPE_X);
	printf("==== PHASE0 v4asm GEOM=%s parts=%u fins=%u steps=%u NX=%u DOM=%.2f CPM=%.0f nu=%.4f V=%.4f alpha=%.2f beta=%.2f seed=%llu\n",
		GEOM.c_str(), n_body_parts, n_fins, STEPS, Nx, dom_frac, cpm_env, nu_lbm, V_lbm, alpha_deg, beta_deg, (unsigned long long)seed);
	printf("==== SOLID_COM %.3f %.3f %.3f (grid %ux%ux%u) ====\n", solid_com.x, solid_com.y, solid_com.z, Nx, Ny, Nz);
	if (OSC_AXIS) printf("==== OSC axis=%d amp_deg=%.4f omega=%.6g rad/step period=%.1f steps ====\n",
		OSC_AXIS, OSC_AMP*180.0f/3.14159265f, OSC_OMEGA, 6.2831853f/OSC_OMEGA);
	const float A = alpha_deg*3.14159265f/180.0f, B2 = beta_deg*3.14159265f/180.0f;
	const float3 U = float3(-V_lbm*cos(A)*cos(B2), -V_lbm*sin(B2), -V_lbm*sin(A)*cos(B2));
	parallel_for(lbm.get_N(), [&](ulong n) { uint x=0u, y=0u, z=0u; lbm.coordinates(n, x, y, z);
		if(lbm.flags[n]!=TYPE_S) { lbm.u.x[n]=U.x; lbm.u.y[n]=U.y; lbm.u.z[n]=U.z; lbm.rho[n]=1.0f; }
		if((x==0u||x==Nx-1u||y==0u||y==Ny-1u||z==0u||z==Nz-1u) && (lbm.flags[n]&TYPE_S)==0u) lbm.flags[n] = TYPE_E; // t8: never overwrite solids
	});
	if (seed) {
		parallel_for(lbm.get_N(), [&](ulong n) {
			if((lbm.flags[n]&TYPE_S) == 0) {
				const float g1 = (float)((n*2654435761u ^ (seed*97531u+13u)) & 0xFFFF)/32768.0f - 1.0f;
				const float g2 = (float)((n*1597334677u ^ (seed*40503u+71u)) & 0xFFFF)/32768.0f - 1.0f;
				const float g3 = (float)((n*374761393u ^ (seed*66826u+5u)) & 0xFFFF)/32768.0f - 1.0f;
				lbm.u.x[n] *= 1.0f + 0.03f*g1; lbm.u.y[n] *= 1.0f + 0.03f*g2; lbm.u.z[n] *= 1.0f + 0.03f*g3;
			}
		});
	}
	const uint SAMPLE = OSC_AXIS ? 100u : 500u;
	const float3 com = center;
	FILE* f = fopen((OUT+"forces"+TAG+".csv").c_str(), "w");
	fprintf(f, "t,fx,fy,fz,tx,ty,tz\n");
	fclose(f);

	for (uint t=0u; t<STEPS; t+=SAMPLE) {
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
		}
		if (getenv("FIELD_DUMP") && (t+SAMPLE)==10000u) { // debug probe (evt_147 follow-up)
			lbm.u.read_from_device();  // re-enqueue at current t -> fresh
			lbm.rho.read_from_device();
			FILE* fd = fopen((OUT+"fielddump_axis.bin").c_str(), "wb");
			if (fd) {
				const ulong nC = (ulong)(Ny/2u) + (ulong)Ny*(ulong)(Ny/2u);
				for (uint x=0u; x<Nx; ++x) {
					const ulong n = x + Nx*nC;
					float r = lbm.rho[n], ux = lbm.u.x[n], uy = lbm.u.y[n], uz = lbm.u.z[n];
					fwrite(&r, sizeof(float), 1, fd);
					fwrite(&ux, sizeof(float), 1, fd);
					fwrite(&uy, sizeof(float), 1, fd);
					fwrite(&uz, sizeof(float), 1, fd);
				}
				fclose(fd);
				const float inv = 1.0f/(float)((ulong)Ny*Nz);
				for (uint px=0u; px<6u; ++px) { // plane stats: x=0,1,2, Nx/2, Nx-2, Nx-1
					const uint xq = (px==0u) ? 0u : (px==1u) ? 1u : (px==2u) ? 2u : (px==3u) ? Nx/2u : (px==4u) ? Nx-2u : Nx-1u;
					double mr=0.0, mx=0.0; float rn=10.0f, rx=0.0f, un=10.0f, ux=0.0f;
					for (ulong k=0ul; k<(ulong)Ny*Nz; ++k) {
						const ulong n = (ulong)xq + Nx*k;
						const float r = lbm.rho[n], uv = lbm.u.x[n];
						mr += r; mx += uv;
						if (r<rn) rn = r; if (r>rx) rx = r;
						if (uv<un) un = uv; if (uv>ux) ux = uv;
					}
					printf("FIELDSTAT x=%u rho %+.6f[%.4f..%.4f] ux %+.5f[%.4f..%.4f]\n",
					       xq, mr*inv, rn, rx, mx*inv, un, ux);
				}
				printf("FIELD_DUMP written\n");
			}
		}
		// F4: refresh the upstream face only with the oscillating inflow for the next block.
		// NOTE: U.x<0 (flow travels toward -x), so the physical inlet is x==Nx-1, NOT x==0.
		// The design patch said "x==0 inlet" which is backwards for this U convention -> smoke
		// test 11-08 showed zero response; fixed to x==Nx-1 (upstream). Outlet x==0 stays static.
		// Phase (t+SAMPLE) equals the CSV timestamp below -> lock-in aligned (design note 2).
		// The downstream face, side faces and the established wake are left untouched.
		if (OSC_AXIS) {
			const float ph = OSC_OMEGA*(float)(t+SAMPLE);
			const float th = OSC_AMP*sinf(ph); // roll angle for axis 3 (design note 3)
			float A_ = A, B2_ = B2;
			if (OSC_AXIS == 1) A_  = A  + OSC_AMP*sinf(ph);
			if (OSC_AXIS == 2) B2_ = B2 + OSC_AMP*sinf(ph);
			const float3 U_ = (OSC_AXIS == 3)
				? float3(U.x, U.y*cosf(th)-U.z*sinf(th), U.y*sinf(th)+U.z*cosf(th))
				: float3(-V_lbm*cosf(A_)*cosf(B2_), -V_lbm*sinf(B2_), -V_lbm*sinf(A_)*cosf(B2_));
			parallel_for(lbm.get_N(), [&](ulong n) { uint x=0u, y=0u, z=0u; lbm.coordinates(n, x, y, z);
				if (x == Nx-1u && (lbm.flags[n]&TYPE_S) == 0u) { lbm.u.x[n]=U_.x; lbm.u.y[n]=U_.y; lbm.u.z[n]=U_.z; }
			});
			lbm.u.write_to_device(); // CRITICAL: run() uploads host->device only in initialize(); later host writes stay invisible on the GPU until explicitly uploaded (rho untouched: device rho stays at initial 1.0 as UPDATE_FIELDS is off)
		}
		lbm.update_force_field();
		const float3 F = lbm.object_force(TYPE_S|TYPE_X);
		const float3 T = lbm.object_torque(solid_com, TYPE_S|TYPE_X); // t8debug2: solid_com is in the SAME centered frame as position() (kernel.cpp:824); passing absolute center made the lever arm wrong by Nx/2
		FILE* g = fopen((OUT+"forces"+TAG+".csv").c_str(), "a");
		fprintf(g, "%u,%.6g,%.6g,%.6g,%.6g,%.6g,%.6g\n", t+SAMPLE, F.x, F.y, F.z, T.x, T.y, T.z);
		fclose(g);
		if (getenv("FIELD_DUMP") && (t+SAMPLE)==10000u) { // t8debug2: sparse F dump for closure analysis
			lbm.F.read_from_device();
			FILE* fd = fopen((OUT+"fdump_sparse.bin").c_str(), "wb");
			if (fd) {
				ulong cnt = 0ul;
				const ulong NC = (ulong)Nx*Ny*Nz;
				for (ulong n=0ul; n<NC; ++n) {
					const float fx_ = lbm.F.x[n], fy_ = lbm.F.y[n], fz_ = lbm.F.z[n];
					if (fx_*fx_+fy_*fy_+fz_*fz_ > 1e-20f) {
						const uchar fl = lbm.flags[n];
						fwrite(&n, sizeof(ulong), 1, fd);
						fwrite(&fl, sizeof(uchar), 1, fd);
						fwrite(&fx_, sizeof(float), 1, fd);
						fwrite(&fy_, sizeof(float), 1, fd);
						fwrite(&fz_, sizeof(float), 1, fd);
						++cnt;
					}
				}
				fclose(fd);
				printf("FDUMP_SPARSE cells=%llu\n", (unsigned long long)cnt);
			}
		}
	}
}
