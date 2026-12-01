#!/usr/bin/env bash
# IFD-Agent Linux 停止脚本
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$(dirname "$ROOT")"; fi
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$ROOT/研发"; fi
cd "$ROOT"
if [ -f logs/api.pid ]; then
  PID="$(cat logs/api.pid)"
  if kill -0 "$PID" 2>/dev/null; then kill "$PID"; echo "已停止 API PID=$PID"; else echo "进程不存在"; fi
  rm -f logs/api.pid
else
  echo "未找到 logs/api.pid，尝试按端口清理"
  pkill -f "uvicorn app:app" || true
fi
if [ "${STOP_DOCKER:-0}" = "1" ] && command -v docker >/dev/null 2>&1; then
  docker compose down && echo "Docker 服务已停止（数据卷保留）"
fi
