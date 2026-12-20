#!/bin/bash
# p15_export.sh — 桌面 WSL: 导出本机 P15 结果 (table.csv + 60s 前写完的 results.json) 供回传 NUC
# 由 C:\Users\nebula\wt_desktop_push.py (schtasks wt-desktop-push 每 2h) 调用; 尚无 P15 结果时 rc=3 跳过
cd /root/sweep_pack_work || exit 9
[ -f P15/table.csv ] || { echo "no P15 table yet"; exit 3; }
files=$(find P15 -name results.json -mmin +1 | sort)
[ -n "$files" ] || { echo "no settled results.json yet"; exit 3; }
rm -f /mnt/d/p15_sync.tgz
tar czf /mnt/d/p15_sync.tgz P15/table.csv $files
echo "desktop: $(echo "$files" | wc -l) results.json -> /mnt/d/p15_sync.tgz"
