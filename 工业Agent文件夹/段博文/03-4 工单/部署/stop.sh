#!/usr/bin/env bash
# 03-4 停止脚本：优先按 PID 停止，兜底按端口查找
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PID_FILE="$ROOT/部署/logs/app.pid"
PORT="${APP_PORT:-8024}"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  kill "$(cat "$PID_FILE")"
  echo "已停止 PID=$(cat "$PID_FILE")"
  rm -f "$PID_FILE"
  exit 0
fi

PIDS="$( { ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null; } | awk -v p=":${PORT}" '$4 ~ p {print $NF}' | grep -o '[0-9]\+' | sort -u || true)"
if [ -n "$PIDS" ]; then
  # shellcheck disable=SC2086
  kill $PIDS
  echo "已按端口 ${PORT} 停止：$PIDS"
else
  echo "未发现运行中的服务"
fi
rm -f "$PID_FILE"
