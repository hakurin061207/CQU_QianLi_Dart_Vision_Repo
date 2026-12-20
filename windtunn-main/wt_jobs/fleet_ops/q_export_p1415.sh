#!/bin/bash
# q_export_p1415.sh — qianli: 导出 P14/P15 已有结果 (table.csv + results.json), 供 NUC 续跑导入
cd ~/sweep_pack_work || exit 9
rm -f ~/p1415_sync.tgz
tar czf ~/p1415_sync.tgz P14/table.csv P15/table.csv $(find P14 P15 -name results.json | sort)
echo "qianli: $(tar tzf ~/p1415_sync.tgz | wc -l) files"
