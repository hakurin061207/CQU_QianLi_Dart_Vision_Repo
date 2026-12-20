# -*- coding: utf-8 -*-
"""patch_t8_debug.py — t8 诊断探针: 场剖面 (叠加在 t8 补丁之上, env 门控 FIELD_DUMP, 2026-12-06)
目的: t8 α=0 收敛稳态 fx=-395 (CD≈9, 物理不可能) — 直接看场: 流速是否 0.05? 域内是否憋压? 出口是否真的在泄?
机制: 出口块每 500 步已 read_from_device (自动 enqueue update_fields), 此刻主机数组新鲜 → 直接写文件.
产出: bin/out/fielddump_axis.bin (轴线 y=z=center, 每点 rho,ux,uy,uz float32 ×Nx) + stdout 面统计.
用法: py -3 patch_t8_debug.py   (对 setup.cpp 原地打补丁, 需重编译)
"""
import io, os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, 'setup.cpp')
s = io.open(P, encoding='utf-8').read()

def rep(a, b, what):
    global s
    assert s.count(a) == 1, '%s: anchor x%d' % (what, s.count(a))
    s = s.replace(a, b)
    print('patched:', what)

rep(u'\t\t\tlbm.rho.write_to_device();\n\t\t}',
    u'''\t\t\tlbm.rho.write_to_device();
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
					printf("FIELDSTAT x=%u rho %+.6f[%.4f..%.4f] ux %+.5f[%.4f..%.4f]\\n",
					       xq, mr*inv, rn, rx, mx*inv, un, ux);
				}
				printf("FIELD_DUMP written\\n");
			}
		}''', 'field probe')

io.open(P, 'w', encoding='utf-8', newline='\n').write(s)
print('setup.cpp debug probe patched OK ->', P)
