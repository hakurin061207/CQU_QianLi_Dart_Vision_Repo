#!/bin/bash
# nuc_import_p15.sh — NUC: 导入桌面回传的 P15 结果 (只补缺不覆盖); 由桌面 wt_desktop_push.py 经 ssh 触发
SP=/root/work/windtunnel/openfoam/airframe-sweep/sweep_packs
[ -f /mnt/d/results_import.py ] && cp /mnt/d/results_import.py $SP/results_import.py
[ -f /mnt/d/p15_sync.tgz ] || { echo "no bundle"; exit 3; }
rm -rf /root/p15_bundle && mkdir -p /root/p15_bundle && tar xzf /mnt/d/p15_sync.tgz -C /root/p15_bundle
python3 $SP/results_import.py /root/p15_bundle /root/sweep_pack_work P15
