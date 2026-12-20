#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""results_import.py — 跨机结果导入 (只补缺, 不覆盖): results.json + 表行
用法: python3 results_import.py <BUNDLE_ROOT> <TARGET_WORK_ROOT> <PACK>
BUNDLE_ROOT/<PACK>/table.csv + <PACK>/g_a*/case_*/results.json  (另一台机器的导出包)
目的: 跨机无判重 → 把先做完的例搬到续跑机器, 续跑队列按 results.json 判重跳过, 不重算
"""
import json, os, shutil, sys

bundle, target, pack = sys.argv[1:4]

def keys(tbl):
    d = {}
    if os.path.isfile(tbl):
        for ln in open(tbl, encoding='utf-8', errors='replace'):
            s = ln.rstrip('\r\n')
            if s[:1].isdigit():
                f = s.split(',')
                try:
                    d['V%g_a%g_b%g' % tuple(float(x) for x in f[:3])] = s
                except Exception:
                    pass
    return d

bt = os.path.join(bundle, pack, 'table.csv')
tt = os.path.join(target, pack, 'table.csv')
# evt_151 后续 (2026-12-07): 建表必须带标准表头 — 裸行表会被跨机合并的表头守卫拒合 (P14/P15 四表实证)
HDR = ('# S_REF=0.010306121 L_REF=0.1146 RHO=1.225 MOMENT_REF=0,0,0\n'
       'V,alpha,beta,de,da,dr,CL,CD,Cm,CY,Cl,Cn\n')
if not os.path.isfile(tt) or os.path.getsize(tt) == 0:
    os.makedirs(os.path.dirname(tt), exist_ok=True)
    with open(tt, 'w', encoding='utf-8', newline='\n') as f:
        f.write(HDR)
elif '# S_REF' not in open(tt, encoding='utf-8', errors='replace').read(300):
    _body = open(tt, encoding='utf-8', errors='replace').read()
    with open(tt, 'w', encoding='utf-8', newline='\n') as f:
        f.write(HDR + _body)
brows, trows = keys(bt), keys(tt)
added, skipped, bad = [], 0, 0
bpack = os.path.join(bundle, pack)
for root, dirs, files in os.walk(bpack):
    if 'results.json' not in files:
        continue
    rel = os.path.relpath(root, bpack)
    tag = os.path.basename(root)[5:]
    dst = os.path.join(target, pack, rel)
    if tag in trows or os.path.isfile(os.path.join(dst, 'results.json')):
        skipped += 1
        continue
    try:   # 半截/损坏的 results.json 不收 (回传包可能取到正在写的文件)
        json.load(open(os.path.join(root, 'results.json'), encoding='utf-8'))
    except Exception:
        bad += 1
        continue
    os.makedirs(dst, exist_ok=True)
    shutil.copy2(os.path.join(root, 'results.json'), os.path.join(dst, 'results.json'))
    if tag in brows:
        need_nl = os.path.isfile(tt) and os.path.getsize(tt) > 0
        if need_nl:
            with open(tt, 'rb') as f:
                f.seek(-1, os.SEEK_END)
                need_nl = f.read(1) != b'\n'
        with open(tt, 'a', encoding='utf-8', newline='\n') as f:
            if need_nl:
                f.write('\n')
            f.write(brows[tag] + '\n')
    trows[tag] = brows.get(tag, '')
    added.append(tag)
print('%s: imported %d cases (%d skipped as already present, %d invalid json ignored) -> %s' % (pack, len(added), skipped, bad, tt))
print('  ' + ' '.join(added))
