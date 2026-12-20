# -*- coding: utf-8 -*-
"""scan_void_mounts.py — 扫作废 LBM 结论的全部挂载点 (2026-12-05 记忆整理员指出的"说改没改")"""
import io, os, re, sys

ROOT = r'D:\WindTunnelSuite'
pats = [r'对拍\s*<\s*2', r'六连验', r'失速区正解', r'手性耦合', r'Nx²', r'定常吸引子', r'LBM 时均']
skip_dirs = ('.git', 'node_modules', 'sweep_pack_work', 'poses', 'vtk', 'collect', 'www', 'tmp')
roots = ['docs', 'guidance_sim', 'memory', 'wt_jobs', 'openfoam', 'devlog']
hits = {}
for r in roots:
    for dp, dn, fn in os.walk(os.path.join(ROOT, r)):
        dn[:] = [d for d in dn if d not in skip_dirs and not d.startswith('pull_')]
        for f in fn:
            if not f.lower().endswith(('.md', '.py', '.json', '.yaml', '.yml', '.txt', '.sh', '.csv')):
                continue
            p = os.path.join(dp, f)
            try:
                if os.path.getsize(p) > 3000000:
                    continue
                ls = io.open(p, encoding='utf-8', errors='replace').read().splitlines()
            except Exception:
                continue
            for i, l in enumerate(ls, 1):
                for pat in pats:
                    if re.search(pat, l):
                        rel = os.path.relpath(p, ROOT).replace(os.sep, '/')
                        hits.setdefault(rel, []).append((i, pat, l.strip()[:150]))
only = sys.argv[1] if len(sys.argv) > 1 else None
for p in sorted(hits):
    if only and only not in p:
        continue
    print(p)
    for i, pat, l in hits[p][:8]:
        print('   %4d [%s] %s' % (i, pat, l))
    if len(hits[p]) > 8:
        print('   ... +%d more' % (len(hits[p]) - 8))
