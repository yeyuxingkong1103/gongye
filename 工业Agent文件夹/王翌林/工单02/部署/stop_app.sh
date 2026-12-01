#!/usr/bin/env bash
# 停止 Streamlit 白盒调试工作台
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PID_FILE="logs/streamlit.pid"
if [[ -f "$PID_FILE" ]]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID" && echo "已停止 Streamlit (PID $PID)"
  else
    echo "进程不存在: $PID"
  fi
  rm -f "$PID_FILE"
else
  echo "未找到 $PID_FILE，尝试按端口结束"
  pkill -f "streamlit run 研发/src/app_mvp_debugger.py" || true
fi
