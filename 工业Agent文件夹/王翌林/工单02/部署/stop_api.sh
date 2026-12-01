#!/usr/bin/env bash
# 停止 FastAPI 接口服务
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PID_FILE="logs/api.pid"
if [[ -f "$PID_FILE" ]]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID" && echo "已停止 API (PID $PID)"
  else
    echo "进程不存在: $PID"
  fi
  rm -f "$PID_FILE"
else
  pkill -f "uvicorn mvp_rag.api:app" || true
fi
