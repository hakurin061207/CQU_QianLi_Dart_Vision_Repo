#!/bin/bash
# rate_probe.sh — 产线速率探针: CPU 拓扑/内存 + 各组相邻 results.json 时间差(分钟, 单槽单例墙钟)
# 用法: bash rate_probe.sh <PACK...>
lscpu | grep -E '^CPU\(s\)|Thread|Core|Model name' | tr -s ' ' | tr '\n' ';'; echo
free -g | sed -n '2p'
cd "$HOME/sweep_pack_work" || exit 9
for pg in "$@"; do
  for g in $pg/g_a*; do
    [ -d "$g" ] || continue
    echo "$g: $(find $g -maxdepth 2 -name results.json -printf '%T@ %p\n' | sort -n | awk 'NR>1{printf "%.0f ", ($1-p)/60} {p=$1}')"
  done
done
echo "queue roots: $(ps -eo pid,ppid,etime,args | grep 'pack_queu[e]' | grep -v 'bash -c' | awk '$2==1{print $1, $3}' | tr '\n' ' ')"
echo "foamRun=$(pgrep -c -x foamRun) keepalive=$(pgrep -fc 'hold_clien[t]')"
df -BG / | tail -1 | awk '{print "disk_avail=" $4}'
