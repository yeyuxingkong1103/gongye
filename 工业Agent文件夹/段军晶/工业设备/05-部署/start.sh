#!/usr/bin/env bash
# =============================================================================
# 启动脚本：后台运行 FastAPI + Agent，并做健康检查
# 用法：
#   bash start.sh
#   PORT=8011 WORKERS=4 bash start.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_HOME="${APP_HOME:-$(cd "${SCRIPT_DIR}/.." && pwd)}"
APP_DIR="${APP_HOME}/02-研发"
CONDA_ROOT="${CONDA_ROOT:-/opt/conda}"
ENV_NAME="${ENV_NAME:-industrial-agent}"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8010}"
WORKERS="${WORKERS:-2}"
RUN_DIR="${SCRIPT_DIR}/run"
PID_FILE="${RUN_DIR}/agent.pid"
LOG_DIR="${APP_DIR}/data/runtime/logs"
LOG_FILE="${LOG_DIR}/app.log"

mkdir -p "${RUN_DIR}" "${LOG_DIR}"

# 已在运行则直接返回
if [ -f "${PID_FILE}" ] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  echo "服务已运行，PID=$(cat "${PID_FILE}")，端口 ${PORT}"
  exit 0
fi

# shellcheck disable=SC1091
if [ -f "${CONDA_ROOT}/etc/profile.d/conda.sh" ]; then
  source "${CONDA_ROOT}/etc/profile.d/conda.sh"
  conda activate "${ENV_NAME}"
else
  echo "警告：未找到 conda，使用当前 Python 环境"
fi

cd "${APP_DIR}"
export PYTHONPATH="${APP_DIR}"
export APP_HOME

echo "启动 uvicorn：${HOST}:${PORT} workers=${WORKERS}"
nohup python -m uvicorn app.main:app \
  --host "${HOST}" --port "${PORT}" --workers "${WORKERS}" \
  >> "${LOG_FILE}" 2>&1 &
echo $! > "${PID_FILE}"

# 健康检查（最多 60 秒）
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo "启动成功：http://127.0.0.1:${PORT}"
    echo "日志：${LOG_FILE}"
    exit 0
  fi
  sleep 2
done

echo "健康检查超时，请查看日志：${LOG_FILE}"
tail -n 40 "${LOG_FILE}" || true
exit 1
