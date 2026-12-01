#!/usr/bin/env bash
# 工单02 MVP 停止脚本
# 用法：bash stop.sh
ROOT="$(cd "$(dirname "$0")" && pwd)"
PID_FILE="$ROOT/logs/mvp_debugger.pid"

if [ ! -f "$PID_FILE" ]; then
  echo "未找到 PID 文件，服务可能未启动"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if kill -0 "$PID" 2>/dev/null; then
  # Streamlit 会派生子进程，整组终止
  pkill -P "$PID" 2>/dev/null || true
  kill "$PID" 2>/dev/null || true
  sleep 1
  echo "已停止 PID=$PID"
else
  echo "进程 $PID 不存在，清理 PID 文件"
fi
rm -f "$PID_FILE"
