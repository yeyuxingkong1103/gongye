#!/usr/bin/env bash
# 工单7 停止脚本
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PIDFILE="${PROJECT_ROOT}/.run/api_workorder.pid"
if [ -f "${PIDFILE}" ]; then
  pid="$(cat "${PIDFILE}")"
  kill -TERM "${pid}" 2>/dev/null || true
  sleep 1
  kill -KILL "${pid}" 2>/dev/null || true
  rm -f "${PIDFILE}"
  echo "[stop] api_workorder 已停止"
else
  echo "[stop] 未找到 pid，跳过"
fi
