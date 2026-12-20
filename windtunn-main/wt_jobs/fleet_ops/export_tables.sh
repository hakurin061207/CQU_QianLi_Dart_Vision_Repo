#!/bin/bash
# export_tables.sh — 导出本机全部包表 (table.csv) 为 tgz, 供桌面侧合并
# 用法: bash export_tables.sh <OUT_TAR>      (qianli: ~/tables.tgz   NUC/桌面: /mnt/d/tables_xxx.tgz)
OUT=${1:?usage: export_tables.sh <OUT_TAR>}
cd "$HOME/sweep_pack_work" || exit 9
rm -f "$OUT"
tar czf "$OUT" --wildcards '*/table.csv' 2>/dev/null || tar czf "$OUT" */table.csv
echo "$(hostname): $(tar tzf "$OUT" | wc -l) tables -> $OUT ($(stat -c %s "$OUT") bytes)"
tar tzf "$OUT" | tr '\n' ' '; echo
