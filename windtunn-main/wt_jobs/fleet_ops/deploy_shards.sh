#!/bin/bash
# deploy_shards.sh — 把 /mnt/d 上的分片 JSON 装进本机 sweep_packs/packs/ 并校验 (NUC/桌面 WSL 用)
# 用法: bash deploy_shards.sh <shard.json ...>
SP=""
for d in /root/work/windtunnel/openfoam/airframe-sweep/sweep_packs "$HOME/windtunnel/openfoam/airframe-sweep/sweep_packs"; do
  [ -f "$d/pack_queue.sh" ] && SP="$d" && break
done
[ -n "$SP" ] || { echo "SP-FAIL: 找不到 sweep_packs"; exit 9; }
for f in "$@"; do
  [ -f "/mnt/d/$f" ] || { echo "MISSING /mnt/d/$f"; exit 3; }
  python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print('  ok', d['shard_file'], d['pack_id'], d['cases'], d['env']['SURF_LEVEL'])" "/mnt/d/$f" || exit 4
  cp "/mnt/d/$f" "$SP/packs/$f"
done
[ -f /mnt/d/results_import.py ] && cp /mnt/d/results_import.py "$SP/results_import.py"
[ -f /mnt/d/pack_audit.py ] && cp /mnt/d/pack_audit.py "$SP/pack_audit.py"
md5sum "$SP"/packs/P1*g?.json | cut -c1-12,34-
echo "SP=$SP"
grep -n "addLayers" -r "$SP/packs/P15g1.json" | head -1
echo "clone_case md5: $(md5sum "$SP/../clone_case.sh" | cut -c1-12)  (期望 7144ba5a38)"
