#!/bin/bash
# stop_all.sh — 停本机全部产线进程 (队列/领包/引擎/求解/网格) 并验证清场
# 铁律: pkill 模式用字符类断自匹配; 本脚本不得与含明文 pack_queue 的重启命令同屏
pkill -9 -f 'pack_queu[e]' 2>/dev/null
pkill -9 -f 'run_pac[k]' 2>/dev/null
pkill -9 -f 'run_sweep_v[2]' 2>/dev/null
pkill -9 -f 'run_solv[e]' 2>/dev/null
pkill -9 -f 'post_proces[s]' 2>/dev/null
pkill -9 -f 'mpiru[n]' 2>/dev/null
pkill -9 -f 'foamRu[n]' 2>/dev/null
pkill -9 -f 'snappyHexMes[h]' 2>/dev/null
pkill -9 -f 'blockMes[h]' 2>/dev/null
pkill -9 -f 'decomposePa[r]' 2>/dev/null
sleep 2
echo "remaining: $(ps -eo args | grep -cE 'pack_queu[e]|run_pac[k]|run_sweep_v[2]|foamRu[n]|mpiru[n]|snappyHexMes[h]|blockMes[h]')"
exit 0
