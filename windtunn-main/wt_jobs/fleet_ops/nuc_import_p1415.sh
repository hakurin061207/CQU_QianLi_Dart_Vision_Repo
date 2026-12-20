#!/bin/bash
# nuc_import_p1415.sh — NUC: 导入 qianli 的 P14/P15 已完成例 (只补缺不覆盖)
SP=/root/work/windtunnel/openfoam/airframe-sweep/sweep_packs
[ -f $SP/results_import.py ] || cp /mnt/d/results_import.py $SP/results_import.py
rm -rf /root/p1415_bundle && mkdir -p /root/p1415_bundle && tar xzf /mnt/d/p1415_sync.tgz -C /root/p1415_bundle
python3 $SP/results_import.py /root/p1415_bundle /root/sweep_pack_work P14
python3 $SP/results_import.py /root/p1415_bundle /root/sweep_pack_work P15
