#!/usr/bin/env bash
# 停止 03-2 演示服务
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$ROOT/部署/logs"
PID_FILE="$LOG_DIR/app.pid"

if [ ! -f "$PID_FILE" ]; then
  echo "未发现 PID 文件，服务可能未启动"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID"
  for _ in $(seq 1 10); do
    if ! kill -0 "$PID" 2>/dev/null; then break; fi
    sleep 1
  done
  echo "已停止，PID=$PID"
else
  echo "进程不存在（PID=$PID），清理 PID 文件"
fi
rm -f "$PID_FILE"
