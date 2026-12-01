#!/usr/bin/env bash
# ============================================================
# 停止 HTTP 服务（优雅退出，超时后强制 kill）
# 用法：bash 部署/stop_api.sh
# ============================================================
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$ROOT/data/logs/api.pid"

if [ ! -f "$PID_FILE" ]; then
  echo "未找到 PID 文件，服务可能未启动"
  exit 0
fi
PID="$(cat "$PID_FILE")"
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID" 2>/dev/null || true
  for _ in $(seq 1 10); do
    kill -0 "$PID" 2>/dev/null || break
    sleep 1
  done
  kill -9 "$PID" 2>/dev/null || true
  echo "已停止 API PID=$PID"
else
  echo "进程不存在: $PID"
fi
rm -f "$PID_FILE"
