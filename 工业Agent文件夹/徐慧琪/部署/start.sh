#!/usr/bin/env bash
# 后台启动服务，写入 PID，并在返回成功前轮询真实健康接口。
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
RUNTIME_DIR="${SCRIPT_DIR}/runtime"
PID_FILE="${RUNTIME_DIR}/app.pid"
LOG_FILE="${RUNTIME_DIR}/app.log"
HOST="${IND_HOST:-127.0.0.1}"
PORT="${IND_PORT:-8000}"
ENV_PREFIX="${IND_CONDA_PREFIX:-${ROOT_DIR}/.conda}"

mkdir -p "${RUNTIME_DIR}"
if [[ -f "${PID_FILE}" ]] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  printf '服务已运行，PID=%s\n' "$(cat "${PID_FILE}")"
  exit 0
fi

# 优先使用项目 Conda 环境，开发机无 Conda 时才回退系统 python3。
if [[ -x "${ENV_PREFIX}/bin/python" ]]; then
  PYTHON=("${ENV_PREFIX}/bin/python")
elif command -v conda >/dev/null 2>&1 && [[ -n "${CONDA_DEFAULT_ENV:-}" ]]; then
  PYTHON=("$(command -v python)")
elif command -v python3 >/dev/null 2>&1; then
  PYTHON=("$(command -v python3)")
else
  printf '未找到 Python，请先执行 install.sh。\n' >&2
  exit 1
fi

# setsid 创建独立进程组，stop.sh 可只停止本应用而不影响其他服务。
cd "${ROOT_DIR}"
if command -v setsid >/dev/null 2>&1; then
  nohup setsid "${PYTHON[@]}" "${ROOT_DIR}/研发/run.py" --host "${HOST}" --port "${PORT}" >>"${LOG_FILE}" 2>&1 &
else
  nohup "${PYTHON[@]}" "${ROOT_DIR}/研发/run.py" --host "${HOST}" --port "${PORT}" >>"${LOG_FILE}" 2>&1 &
fi
PID=$!
printf '%s\n' "${PID}" > "${PID_FILE}"

# 最多等待 30 秒；失败时保留日志供排查并删除无效 PID。
for attempt in $(seq 1 30); do
  if bash "${SCRIPT_DIR}/healthcheck.sh" >/dev/null 2>&1; then
    printf '启动成功：http://%s:%s，PID=%s，日志=%s\n' "${HOST}" "${PORT}" "${PID}" "${LOG_FILE}"
    exit 0
  fi
  if ! kill -0 "${PID}" 2>/dev/null; then
    printf '进程已退出，请检查 %s\n' "${LOG_FILE}" >&2
    rm -f "${PID_FILE}"
    exit 1
  fi
  sleep 1
done

printf '健康检查超时，执行停止清理。\n' >&2
bash "${SCRIPT_DIR}/stop.sh" || true
exit 1
