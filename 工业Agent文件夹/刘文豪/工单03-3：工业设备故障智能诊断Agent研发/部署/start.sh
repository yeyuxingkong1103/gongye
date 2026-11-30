#!/usr/bin/env bash
# 工单6 启动脚本：起诊断 Agent API(:8006)
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
mkdir -p "${PROJECT_ROOT}/.run" "${PROJECT_ROOT}/logs"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"
nohup uvicorn 工单6_故障诊断Agent.研发.src.api_agent:app \
    --host 0.0.0.0 --port 8006 > logs/api_agent.log 2>&1 &
echo $! > .run/api_agent.pid
for i in $(seq 1 40); do
  curl -fsS http://127.0.0.1:8006/health >/dev/null 2>&1 && { echo "[start] 就绪"; curl -s http://127.0.0.1:8006/health; echo; exit 0; }
  sleep 1
done
echo "[start] 健康检查超时" >&2; exit 1
