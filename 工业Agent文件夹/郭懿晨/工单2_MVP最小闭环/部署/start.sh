#!/usr/bin/env bash
# ============================================================
# 工单02 启动脚本：起 FastAPI 问答服务 + Streamlit 白盒台
# 用法：bash start.sh
# ============================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
RUN_DIR="${PROJECT_ROOT}/.run"
LOG_DIR="${PROJECT_ROOT}/logs"
mkdir -p "${RUN_DIR}" "${LOG_DIR}"
CONDA_BASE="$(conda info --base)"
# shellcheck disable=SC1091
source "${CONDA_BASE}/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"

echo "[start] 启动 FastAPI 问答服务 :8002"
nohup uvicorn 工单2_MVP最小闭环.研发.src.api_mvp:app \
    --host 0.0.0.0 --port 8002 > "${LOG_DIR}/api_mvp.log" 2>&1 &
echo $! > "${RUN_DIR}/api_mvp.pid"

echo "[start] 启动 Streamlit 白盒调试台 :8501"
nohup streamlit run "工单2_MVP最小闭环/研发/src/app_mvp_debugger.py" \
    --server.port 8501 --server.address 0.0.0.0 \
    > "${LOG_DIR}/streamlit.log" 2>&1 &
echo $! > "${RUN_DIR}/streamlit.pid"

# 健康检查（最多等待 30s）
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:8002/health" >/dev/null 2>&1; then
    echo "[start] 服务就绪: http://127.0.0.1:8002/health"
    curl -s "http://127.0.0.1:8002/health"; echo
    exit 0
  fi
  sleep 1
done
echo "[start] 警告：健康检查超时，请查看 ${LOG_DIR}/api_mvp.log" >&2
exit 1
