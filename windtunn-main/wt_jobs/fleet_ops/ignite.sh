#!/bin/bash
# ignite.sh — 单队列点火 (ssh 直执通道), 内建防双跑: 已有队列则拒绝点火
# 用法: bash ignite.sh <NP> <SLOTS> <PACK...>
#   2026-12-05 基准: 三机单槽吞吐均高于双槽 (内存带宽瓶颈) → 一律 SLOTS=1
NP=${1:?usage: ignite.sh <NP> <SLOTS> <PACK...>}
SLOTS=${2:?usage: ignite.sh <NP> <SLOTS> <PACK...>}
shift 2
cd /root/work/windtunnel/openfoam/airframe-sweep/sweep_packs 2>/dev/null || cd ~/windtunnel/openfoam/airframe-sweep/sweep_packs || { echo CD-FAIL; exit 9; }
if pgrep -f 'pack_queu[e]' >/dev/null 2>&1; then
  echo "QUEUE-ALREADY-RUNNING — abort (先跑 stop_all.sh)"
  ps -eo pid,ppid,etime,args | grep 'pack_queu[e]' | grep -v 'bash -c' | awk '$2==1'
  exit 3
fi
setsid nohup bash pack_queue.sh "$NP" "$SLOTS" "$@" >> "$HOME/sweep_pack_work/queue.log" 2>&1 < /dev/null &
sleep 12
echo "== top-level roots (期望恰好 1 行) =="
ps -eo pid,ppid,etime,args | grep 'pack_queu[e]' | grep -v 'bash -c' | awk '$2==1'
echo "== run_pack =="
ps -eo pid,ppid,args | grep 'run_pac[k]' | grep -v 'bash -c' | awk '{print $1, "ppid="$2, $4, $5}'
tail -3 "$HOME/sweep_pack_work/queue.log"
exit 0
