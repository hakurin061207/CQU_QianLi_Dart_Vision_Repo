# -*- coding: utf-8 -*-
"""scan_damp_mounts.py — 扫阻尼导数 (damp/Cmq/Cnr/动导数) 的全部陈述点, 标出缺作废警示的 (2026-12-05)"""
import io, os, re, sys

ROOT = r'D:\WindTunnelSuite'
pat = re.compile(r'Cmq|Cnr|动导数|damp_defaults|damp\b')
warn = re.compile(r'VOID_SOURCE|作废|2026-12-05')
skip_dirs = ('.git', 'node_modules', 'sweep_pack_work', 'poses', 'vtk', 'collect', 'www', 'tmp', 'out', 'repro')
roots = ['docs', 'guidance_sim', 'memory', 'wt_jobs', 'openfoam']
only = sys.argv[1] if len(sys.argv) > 1 else None
for r in roots:
    for dp, dn, fn in os.walk(os.path.join(ROOT, r)):
        dn[:] = [d for d in dn if d not in skip_dirs and not d.startswith('pull_')]
        for f in fn:
            if not f.lower().endswith(('.md', '.py', '.yaml', '.yml', '.txt', '.sh')):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, '/')
            if only and only not in rel:
                continue
            try:
                ls = io.open(p, encoding='utf-8', errors='replace').read().splitlines()
            except Exception:
                continue
            rows = [(i, l.strip()[:170]) for i, l in enumerate(ls, 1) if pat.search(l)]
            if not rows:
                continue
            nw = sum(1 for i, l in rows if warn.search(ls[i - 1]))
            print('%s  (mentions=%d, with-warning=%d)' % (rel, len(rows), nw))
            if '-v' in sys.argv:
                for i, l in rows[:14]:
                    flag = 'W' if warn.search(ls[i - 1]) else ' '
                    print('   %4d %s %s' % (i, flag, l))
