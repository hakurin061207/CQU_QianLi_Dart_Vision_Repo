#!/usr/bin/env bash
# 扫气完成通知 v2 (11-24 曼波降噪: 无穷弹窗问题)
#   默认: 只写日志行 (不弹 toast)
#   弹窗条件: NOTIFY_TOAST=1 环境变量 (发车时指定关键包) 或 标题含 [重要]
#   usage: notify_done.sh <标题> <内容>
TITLE="${1:?usage: notify_done.sh <title> <body>}"
BODY="${2:?usage: notify_done.sh <title> <body>}"
echo "[notify] $TITLE | $BODY"

# 弹窗门槛: 显式 NOTIFY_TOAST=1 或标题带 [重要] 标记
case "${NOTIFY_TOAST:-0}" in
  1) ;;
  *) case "$TITLE" in *"[重要]"*) ;; *) exit 0;; esac;;
esac

PS1W="/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
PS_EXE="$PS1W"
[ -x "$PS_EXE" ] || PS_EXE="powershell.exe"
"$PS_EXE" -NoProfile -ExecutionPolicy Bypass -File \
  "D:\WindTunnelSuite\openfoam\airframe-sweep\notify.ps1" \
  -Title "$TITLE" -Body "$BODY" >/dev/null 2>&1 || true
