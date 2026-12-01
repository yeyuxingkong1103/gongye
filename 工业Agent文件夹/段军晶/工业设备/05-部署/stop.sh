#!/usr/bin/env bash
# =============================================================================
# 停止脚本：优雅停止 uvicorn，超时后强制结束
# 用法：bash stop.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="${SCRIPT_DIR}/run"
PID_FILE="${RUN_DIR}/agent.pid"

if [ ! -f "${PID_FILE}" ]; then
  echo "未找到 PID 文件，尝试按进程名清理"
  pkill -f "uvicorn app.main:app" 2>/dev/null && echo "已停止残留进程" || echo "没有运行中的服务"
  exit 0
fi

PID="$(cat "${PID_FILE}")"
if ! kill -0 "${PID}" 2>/dev/null; then
  echo "进程 ${PID} 不存在，清理 PID 文件"
  rm -f "${PID_FILE}"
  exit 0
fi

echo "停止进程 ${PID} ..."
kill "${PID}" 2>/dev/null || true

for i in $(seq 1 15); do
  if ! kill -0 "${PID}" 2>/dev/null; then
    echo "已优雅停止"
    rm -f "${PID_FILE}"
    pkill -f "uvicorn app.main:app" 2>/dev/null || true
    exit 0
  fi
  sleep 1
done

echo "优雅停止超时，强制结束"
kill -9 "${PID}" 2>/dev/null || true
pkill -f "uvicorn app.main:app" 2>/dev/null || true
rm -f "${PID_FILE}"
echo "已停止"
