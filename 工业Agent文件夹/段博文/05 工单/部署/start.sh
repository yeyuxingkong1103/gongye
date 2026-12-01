#!/usr/bin/env bash
# 工单05 质量平台启动脚本
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QUALITY_DIR="$(cd "$ROOT/../研发/代码/quality" && pwd)"
PID_FILE="${ROOT}/quality.pid"
LOG_DIR="${ROOT}/logs"
mkdir -p "${LOG_DIR}"

if [ -f "${PID_FILE}" ] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  echo "质量平台已运行，PID=$(cat "${PID_FILE}")"
  exit 0
fi

# shellcheck disable=SC1091
[ -f "${QUALITY_DIR}/.venv/bin/activate" ] && source "${QUALITY_DIR}/.venv/bin/activate"
set -a
[ -f "${ROOT}/.env" ] && source "${ROOT}/.env"
set +a

HOST="${QUALITY_HOST:-0.0.0.0}"
PORT="${QUALITY_PORT:-8038}"
cd "${QUALITY_DIR}"
nohup python run.py --host "${HOST}" --port "${PORT}" \
  > "${LOG_DIR}/quality.log" 2>&1 &
echo $! > "${PID_FILE}"
sleep 3

if bash "${ROOT}/healthcheck.sh" >/dev/null 2>&1; then
  echo "启动成功：http://${HOST}:${PORT}，PID=$(cat "${PID_FILE}")"
else
  echo "启动失败，查看日志：${LOG_DIR}/quality.log"
  exit 1
fi
