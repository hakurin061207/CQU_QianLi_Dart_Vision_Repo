#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_shards.py — 尾单按组切分片 (2026-12-05 速率再平衡)
分片沿用母包 pack_id → run_pack.sh 的 ROOT=$WORK_ROOT/$PACK_ID 共用母包目录 (判重/续跑/合并来源都不变)。
背景: 槽位是并行流, 整包粒度下单槽扛 50 例串行 (NUC 1.07 例/h → 47h); 实测 qianli 2.3 / NUC1 1.07 / NUC2 1.18 例/h/槽,
      剩余 284 例 → 切分片后各槽 ~30-34h 收工 (整包粒度 48h+)。
用法: py -3 make_shards.py   (直接写入本仓库 sweep_packs/packs/, 随后 git 提交 + scp 分发)
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
PACKS = os.path.join(HERE, 'packs')

# 分片名: (母包, 组切片 start, 组切片 end)
SHARDS = {
    # 单槽顺序流排班 (2026-12-05 基准: 三机单槽吞吐均高于双槽, 全部改 1 槽)
    # NUC1 (NP8, ~1.8 例/h): P16 P14g1 P15g1          qianli (NP10, ~2.2 例/h): P07 P10 P11 (整包, 不切)
    # NUC2  (NP6, ~1.8 例/h): P13 P17 P14g2 P14g3 P15g2 [P15g3 兜底]
    # 桌面 (小强度, 仅空闲时): P15g3
    'P15g1': ('P15', 0, 2),   # 22 例 (a=+27.5 两组)
    'P15g2': ('P15', 2, 3),   # 11 例 (a=+30)
    'P15g3': ('P15', 3, 5),   # 22 例 (a=-30 两组)
    'P14g1': ('P14', 0, 3),   # 33 例 (a=-27.5/-25)
    'P14g2': ('P14', 3, 4),   # 11 例 (a=+25, b=-5)
    'P14g3': ('P14', 4, 5),   # 11 例 (a=+25, b=+5)
}

NOTE = ('尾单执行分片 (2026-12-05 速率再平衡): 沿用母包 pack_id 共用母包工作目录, 仅跑 group_range 内的组; '
        '母包 packs/<pack_id>.json 仍是完整定义, 分片用完即弃, 不进 index.json')

for name, (parent, a, b) in SHARDS.items():
    src = os.path.join(PACKS, parent + '.json')
    p = json.load(open(src, encoding='utf-8'))
    shard = {
        'pack_id': p['pack_id'],
        'priority': p.get('priority'),
        'groups': p['groups'][a:b],
        'V': p['V'],
        'cases': (b - a) * len(p['V']),
        'env': p['env'],
        'status': 'pending',
        'assigned_to': None,
        'shard_of': parent,
        'shard_file': name,
        'group_range': [a, b],
        'note': NOTE,
    }
    out = os.path.join(PACKS, name + '.json')
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(shard, f, ensure_ascii=False, indent=1)
    print('%-6s <- %s groups[%d:%d] cases=%d  groups=%s' % (
        name, parent, a, b, shard['cases'], [(g['alpha'], g['beta']) for g in shard['groups']]))

# index.json 的 env 是生成时刻的默认值快照, SURF_LEVEL 仍停在 6 (与各包 JSON 的 5 不一致) → 对齐
idx = os.path.join(PACKS, 'index.json')
txt = open(idx, encoding='utf-8').read()
head, sep, tail = txt.partition('"packs"')
if '"SURF_LEVEL": 6' in head:
    head = head.replace('"SURF_LEVEL": 6', '"SURF_LEVEL": 5', 1)
    with open(idx, 'w', encoding='utf-8', newline='\n') as f:
        f.write(head + sep + tail)
    print('index.json env.SURF_LEVEL 6 -> 5 (对齐包 JSON; 分片不进索引)')
else:
    print('index.json env.SURF_LEVEL 已是 5 或格式异常, 未改')
