# -*- coding: utf-8 -*-
"""patch_t8_debug2.py — t8 诊断第二版 (2026-12-06, evt_148 后续, 深查工位结论落地):
①力矩中心修复: object_torque 传 solid_com (中心系, object_center_of_mass 同框架) 替代绝对坐标 center
  ——深查实证: position() 已是域中心系 (kernel.cpp:824-826), setup 传 (0.5Nx,...) 致杠杆臂错 Nx/2, ty≈F_x·Ny/2 伪迹。
②稀疏 F dump: FIELD_DUMP 时把 |F|>0 的格 (索引 u64, flags u8, Fx Fy Fz f32) 写 fielddump_sparse.bin,
  供本地分析 ΣF/旗标分布/空间分布 → 裁决"求和面不闭合漏环境压"假设。
用法: py -3 patch_t8_debug2.py (对已打 v1 调试补丁的 setup.cpp 原地打补丁, 需重编译)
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

rep(u'		const float3 T = lbm.object_torque(com, TYPE_S|TYPE_X);',
    u'		const float3 T = lbm.object_torque(solid_com, TYPE_S|TYPE_X); // t8debug2: solid_com is in the SAME centered frame as position() (kernel.cpp:824); passing absolute center made the lever arm wrong by Nx/2', 'torque center fix')

rep(u'''		fprintf(g, "%u,%.6g,%.6g,%.6g,%.6g,%.6g,%.6g\\n", t+SAMPLE, F.x, F.y, F.z, T.x, T.y, T.z);
		fclose(g);''',
    u'''		fprintf(g, "%u,%.6g,%.6g,%.6g,%.6g,%.6g,%.6g\\n", t+SAMPLE, F.x, F.y, F.z, T.x, T.y, T.z);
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
				printf("FDUMP_SPARSE cells=%llu\\n", (unsigned long long)cnt);
			}
		}''', 'sparse F dump')

io.open(P, 'w', encoding='utf-8', newline='\n').write(s)
print('setup.cpp debug2 patched OK ->', P)
