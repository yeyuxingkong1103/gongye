#!/usr/bin/env bash
# 启动 HTTP 服务（前台进程托管到 nohup），默认端口 8031
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PORT="${WO31_API_PORT:-8031}"
PID_FILE="${ROOT}/logs/api.pid"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || command -v python)}"
mkdir -p "${ROOT}/logs"
cd "${ROOT}"
export PYTHONPATH="${ROOT}/研发/src:${PYTHONPATH:-}"
if [ -f "${PID_FILE}" ] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  echo "API 已在运行，PID=$(cat "${PID_FILE}")"
  exit 0
fi
nohup "${PYTHON_BIN}" -m uvicorn wo031.api.server:app --host 0.0.0.0 --port "${PORT}" \
  > "${ROOT}/logs/api.log" 2>&1 &
echo $! > "${PID_FILE}"
echo "API 启动中：http://127.0.0.1:${PORT}/docs  PID=$(cat "${PID_FILE}")"
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    echo "健康检查通过"; exit 0
  fi
  sleep 1
done
echo "健康检查超时，请查看 logs/api.log" >&2
exit 1
