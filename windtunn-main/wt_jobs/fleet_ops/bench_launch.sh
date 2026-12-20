#!/bin/bash
# bench_launch.sh — 后台拉起本机效率基准 (NUC/WSL 用). 参数在 INVOC 变量里按机型改.
# NUC1 (WSL 16 CPU: 4P+8E): 单槽 6/8/12 + 双槽 7   NUC2 (WSL 6C/12T): 单槽 6/12 + 双槽 6
INVOC=${1:-"P08 7 6 8 12"}
setsid nohup bash /mnt/d/bench_all.sh $INVOC > /mnt/d/bench.log 2>&1 < /dev/null &
sleep 3
cat /mnt/d/bench.log
