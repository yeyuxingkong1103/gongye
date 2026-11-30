#!/usr/bin/env bash
# 工单3 启动脚本：起 E2E 集成 API(:8003)
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
mkdir -p "${PROJECT_ROOT}/.run" "${PROJECT_ROOT}/logs"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"
nohup uvicorn 工单3_智能化总体集成.研发.src.api_e2e:app \
    --host 0.0.0.0 --port 8003 > logs/api_e2e.log 2>&1 &
echo $! > .run/api_e2e.pid
for i in $(seq 1 40); do
  curl -fsS http://127.0.0.1:8003/health >/dev/null 2>&1 && { echo "[start] 就绪"; curl -s http://127.0.0.1:8003/health; echo; exit 0; }
  sleep 1
done
echo "[start] 健康检查超时" >&2; exit 1
