#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pack_audit.py — 包数据完整性审计/修复 (2026-12-05)
用法: python3 pack_audit.py <WORK_ROOT> [--apply] [PACK ...]
每 case 检查: addLayers 标志(true=SURF6 毒层) / results.json / log.foamRun 正常收尾(End, 无 FATAL/nan)
表规则: 每 key 保留与当前 results.json 系数一致的那条 (多条时从末行往前找); 无效 case 的行剔除
--apply: 无效 case 隔离到 <WORK_ROOT>/../sweep_pack_quarantine/<pack>/, 原表备份 .bak_1205 后重写
"""
import json, os, re, shutil, sys

def norm(s):
    return '%g' % float(s)

def foam_state(path):
    if not os.path.isfile(path):
        return 'nolog'
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2); f.seek(max(0, f.tell() - 6000))
            txt = f.read().decode('utf-8', 'replace')
    except OSError:
        return 'unreadable'
    low = txt.lower()
    if 'foam fatal' in low or 'sigfpe' in low or 'floating point exception' in low or 'mpi_abort' in low:
        return 'fatal'
    if re.search(r'(?<![a-z])nan(?![a-z])', low):
        return 'nan'
    # 本管线 mpirun 日志正常收尾: "End" 之后还有 "Finalising parallel run"; 超订时多 rank 并发打印会把末行冲成碎片
    # (如 "el run") → 只认尾部是否出现独立的 End 行 (被杀/截断的日志走不到 End)
    return 'end' if re.search(r'^\s*End\s*$', txt, re.M) else 'noend'

def layers_flag(case):
    p = os.path.join(case, 'system', 'snappyHexMeshDict')
    if not os.path.isfile(p):
        return '?'
    try:
        m = re.search(r'^\s*addLayers\s+(\w+)', open(p, errors='replace').read(), re.M)
    except OSError:
        return '?'
    return m.group(1) if m else '?'

def audit_pack(root, pack):
    P = os.path.join(root, pack)
    if not os.path.isdir(P):
        return None
    cases = {}
    for g in sorted(os.listdir(P)):
        gd = os.path.join(P, g)
        if not (g.startswith('g_a') and os.path.isdir(gd)):
            continue
        for c in sorted(os.listdir(gd)):
            cd = os.path.join(gd, c)
            if not (c.startswith('case_') and os.path.isdir(cd)):
                continue
            rj = os.path.join(cd, 'results.json')
            has_sys = os.path.isfile(os.path.join(cd, 'system', 'snappyHexMeshDict'))
            imported = os.path.isfile(rj) and not has_sys   # 跨机导入例 (results_import 回传): 只有 results.json, 无网格/日志
            info = {'layers': 'imported' if imported else layers_flag(cd),
                    'foam': 'imported' if imported else foam_state(os.path.join(cd, 'log.foamRun')),
                    'has_res': os.path.isfile(rj), 'resid': None}
            if info['has_res']:
                try:
                    rj_d = json.load(open(rj))
                    info['resid'] = rj_d.get('residual_rel')
                    info['nsamp'] = rj_d.get('n_samples')
                    info['coeffs'] = rj_d.get('coeffs')
                except Exception:
                    info['resid'] = 'badjson'
            cases[c[5:]] = (cd, info)
    tp = os.path.join(P, 'table.csv')
    rows, others = [], []
    if os.path.isfile(tp):
        for ln in open(tp, encoding='utf-8', errors='replace'):
            s = ln.rstrip('\r\n')
            if s[:1].isdigit():
                f = s.split(',')
                try:
                    key = (norm(f[0]), norm(f[1]), norm(f[2]))
                except Exception:
                    others.append(s); continue
                rows.append((key, 'V%s_a%s_b%s' % key, s))
            else:
                others.append(s)
    by_tag = {}
    for key, tag, s in rows:
        by_tag.setdefault(tag, []).append(s)

    def row_matches(s, coeffs):
        # 表行 de..Cn 为 %.6f, results.json 为全精度 → 按四舍五入到 6 位后比较 (容差 5.1e-7)。
        # 不用字符串比较 ('%.6f' % -0.0 = '-0.000000' 会把有效行误判); 列数必须齐全 (防 zip 静默截断)。
        f = s.split(',')
        try:
            vals = [float(x) for x in f[3:12]]
            ref = [coeffs[k] for k in ('de', 'da', 'dr', 'CL', 'CD', 'Cm', 'CY', 'Cl', 'Cn')]
        except Exception:
            return False
        if len(f) != 12 or len(vals) != 9:
            return False
        return all(abs(v - r) <= 5.1e-7 for v, r in zip(vals, ref))

    valid, bad, nsamp = [], {}, []
    for tag in sorted(set(by_tag) | set(t for t, (cd, i) in cases.items() if i['has_res'])):
        cd, info = cases.get(tag, (None, None))
        if cd is None:
            bad.setdefault('row-no-case', []).append(tag)
        elif info['layers'] not in ('false', 'imported'):
            # 只有明确的 addLayers false 才放行; true/yes/on/1/__ADDLAYERS__/缺 dict(?) 一律拦下 (12-05 交叉核验指出漏判)
            bad.setdefault('layers=%s(非 false)' % info['layers'], []).append(tag)
        elif not info['has_res']:
            bad.setdefault('no-results.json', []).append(tag)
        elif info['foam'] == 'imported':
            # 导入例: 源机已过审计, 本机无日志可查 → 只认 表行↔results.json 系数一致 (否则 --apply 会把导入例当无效隔离重算)
            hit = next((s for s in reversed(by_tag.get(tag, [])) if info.get('coeffs') and row_matches(s, info['coeffs'])), None)
            if hit is None:
                bad.setdefault('imported row≠results.json', []).append(tag)
            else:
                valid.append((tag, hit))
                if isinstance(info.get('nsamp'), int):
                    nsamp.append(info['nsamp'])
        elif info['foam'] != 'end':
            bad.setdefault('foam=' + info['foam'], []).append(tag)
        elif not info.get('coeffs'):
            bad.setdefault('results.json 无 coeffs', []).append(tag)
        else:
            hit = next((s for s in reversed(by_tag.get(tag, [])) if row_matches(s, info['coeffs'])), None)
            if hit is None:
                bad.setdefault('row≠results.json(无一致行)', []).append(tag)
            else:
                valid.append((tag, hit))
                if isinstance(info.get('nsamp'), int):
                    nsamp.append(info['nsamp'])
    infos = [i for cd, i in cases.values()]
    res_ok = [float(i['resid']) for i in infos if i['has_res'] and isinstance(i['resid'], (int, float))]
    return {'pack': pack, 'raw': len(rows), 'keys': len(by_tag), 'valid': len(valid), 'bad': bad,
            'n_cases': len(cases),
            'layers': {k: sum(1 for i in infos if i['layers'] == k) for k in ('true', 'false', 'imported', '?')},
            'foam': {k: sum(1 for i in infos if i['has_res'] and i['foam'] == k)
                     for k in ('end', 'noend', 'fatal', 'nan', 'nolog', 'imported')},
            'resid_max': max(res_ok) if res_ok else None, 'nsamp_min': min(nsamp) if nsamp else None,
            'valid_rows': valid, 'others': others, 'case_dirs': cases}

def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    apply = '--apply' in sys.argv
    root = args[0].rstrip('/')
    packs = args[1:] or sorted(p for p in os.listdir(root) if re.match(r'P\d+', p))
    tot_raw = tot_valid = 0
    for pack in packs:
        r = audit_pack(root, pack)
        if not r:
            continue
        tot_raw += r['raw']; tot_valid += r['valid']
        print('%-5s raw=%-3d keys=%-3d VALID=%-3d cases=%-3d layers=%s foam=%s resid_max=%s nsamp_min=%s' % (
            r['pack'], r['raw'], r['keys'], r['valid'], r['n_cases'], r['layers'], r['foam'],
            '%.3f' % r['resid_max'] if r['resid_max'] is not None else '-', r['nsamp_min']))
        for k, v in r['bad'].items():
            print('    BAD %-22s x%d: %s' % (k, len(v), ' '.join(v[:6]) + (' ...' if len(v) > 6 else '')))
        if apply and (r['bad'] or r['raw'] != r['valid']):
            q = os.path.join(os.path.dirname(root), 'sweep_pack_quarantine', r['pack'])
            nq = 0
            for k, v in r['bad'].items():
                for tag in v:
                    cd = r['case_dirs'].get(tag, (None, None))[0]
                    if cd and os.path.isdir(cd):
                        os.makedirs(q, exist_ok=True)
                        shutil.move(cd, os.path.join(q, 'case_' + tag))
                        nq += 1
            tp = os.path.join(root, r['pack'], 'table.csv')
            if os.path.isfile(tp):
                shutil.copy2(tp, tp + '.bak_1205')
            with open(tp, 'w', encoding='utf-8', newline='\n') as f:
                for s in r['others']:
                    if s.strip():
                        f.write(s + '\n')
                for tag, s in sorted(r['valid_rows']):
                    f.write(s + '\n')
            print('    APPLIED: quarantined %d cases, table raw %d -> %d (backup .bak_1205)' % (nq, r['raw'], r['valid']))
    print('TOTAL raw=%d valid=%d' % (tot_raw, tot_valid))

if __name__ == '__main__':
    main()
