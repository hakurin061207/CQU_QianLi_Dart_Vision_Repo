# -*- coding: utf-8 -*-
"""dedupe_1207.py — 跨机同键去重合并 (evt_151 后续): 同键同值=转存冗余(去重), 同键异值=事故(报错退出)
输入: wt_jobs/collect/pull_1207_{qianli,nuc1,nuc2,desktop}/<pack>/table.csv
输出: wt_jobs/collect/pull_1207_all/<pack>/table.csv (每 pack 一张, 保头, 同键留首见)
"""
import io, os, sys

ROOT = r'D:\WindTunnelSuite\wt_jobs\collect'
SRC = ['pull_1207_qianli', 'pull_1207_nuc1', 'pull_1207_nuc2', 'pull_1207_desktop']
DST = os.path.join(ROOT, 'pull_1207_all')

conflicts = []
packs = {}
for src in SRC:
    sd = os.path.join(ROOT, src)
    if not os.path.isdir(sd):
        continue
    for pk in sorted(os.listdir(sd)):
        tp = os.path.join(sd, pk, 'table.csv')
        if not os.path.isfile(tp):
            continue
        hdr, rows = [], {}
        meta = []
        for ln in io.open(tp, encoding='utf-8', errors='replace'):
            s = ln.rstrip('\r\n')
            if s.startswith('#'):
                meta.append(s)
                continue
            if not s:
                continue
            if s[0].isalpha():
                hdr = [s]
                continue
            f = s.split(',')
            key = tuple(round(float(x), 4) for x in f[:6])
            if key in rows and rows[key][0] != s:
                conflicts.append('%s %s key=%s: %r vs %r' % (src, pk, key, rows[key][0][:60], s[:60]))
            rows.setdefault(key, (s, src))
        packs.setdefault(pk, {'meta': meta, 'hdr': hdr, 'rows': {}})
        p = packs[pk]
        if meta and len(meta) > len(p['meta']):
            p['meta'] = meta
        if hdr and not p['hdr']:
            p['hdr'] = hdr
        for k, v in rows.items():
            if k not in p['rows']:
                p['rows'][k] = v

if conflicts:
    print('CONFLICTS (同键异值 = 事故): %d' % len(conflicts))
    for c in conflicts[:10]:
        print('  ' + c)
    sys.exit(4)

os.makedirs(DST, exist_ok=True)
tot = 0
for pk, p in sorted(packs.items()):
    od = os.path.join(DST, pk)
    os.makedirs(od, exist_ok=True)
    with io.open(os.path.join(od, 'table.csv'), 'w', encoding='utf-8', newline='\n') as f:
        for m in p['meta']:
            f.write(m + '\n')
        for h in p['hdr']:
            f.write(h + '\n')
        for k, (s, src) in sorted(p['rows'].items()):
            f.write(s + '\n')
    tot += len(p['rows'])
    print('%-6s rows=%d' % (pk, len(p['rows'])))
print('TOTAL unique rows=%d (跨机去重后)' % tot)
