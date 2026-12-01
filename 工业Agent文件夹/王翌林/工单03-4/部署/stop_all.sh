#!/usr/bin/env bash
# 停止 03-4 API 服务
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PID_FILE="data/logs/api.pid"

if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    for _ in $(seq 1 20); do
      kill -0 "$PID" 2>/dev/null || break
      sleep 0.3
    done
    kill -9 "$PID" 2>/dev/null || true
    echo "已停止 PID=$PID"
  else
    echo "PID 文件存在但进程已退出"
  fi
  rm -f "$PID_FILE"
else
  echo "未找到 PID 文件，尝试匹配 uvicorn 进程"
  pkill -f "wo034.api.server:app" 2>/dev/null && echo "已停止" || echo "无运行中的服务"
fi

# 清理 uvicorn 子进程（reload/worker 场景）
pkill -f "uvicorn wo034.api.server:app" 2>/dev/null || true
exit 0
