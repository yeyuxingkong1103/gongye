#!/usr/bin/env bash
# 工单8 停止脚本（本地 + Docker 模式）
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PIDFILE="${PROJECT_ROOT}/.run/gateway.pid"
if [ -f "${PIDFILE}" ]; then
  pid="$(cat "${PIDFILE}")"
  kill -TERM "${pid}" 2>/dev/null || true
  sleep 1
  kill -KILL "${pid}" 2>/dev/null || true
  rm -f "${PIDFILE}"
  echo "[stop] gateway 已停止"
fi
if [ "${USE_DOCKER:-0}" = "1" ] && command -v docker >/dev/null 2>&1; then
  docker compose -f "${PROJECT_ROOT}/工单8_私有化部署与推理加速/部署/docker-compose.yml" down || true
  echo "[stop] docker compose 已停止"
fi
