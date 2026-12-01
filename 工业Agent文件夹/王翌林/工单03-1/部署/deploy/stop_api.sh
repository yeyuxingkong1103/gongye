#!/usr/bin/env bash
# 停止 HTTP 服务
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PID_FILE="${ROOT}/logs/api.pid"
if [ -f "${PID_FILE}" ]; then
  PID="$(cat "${PID_FILE}")"
  if kill -0 "${PID}" 2>/dev/null; then
    kill "${PID}" && echo "已停止 API PID=${PID}"
  else
    echo "PID=${PID} 已不存在"
  fi
  rm -f "${PID_FILE}"
else
  echo "未找到 ${PID_FILE}，尝试按进程名清理"
  pkill -f "uvicorn wo031.api.server:app" || true
fi
