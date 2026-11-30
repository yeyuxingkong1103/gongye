#!/usr/bin/env bash
# 工单9 启动脚本：起监控与门禁 API(:8009)
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
mkdir -p "${PROJECT_ROOT}/.run" "${PROJECT_ROOT}/logs"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"
nohup uvicorn 工单9_全链路监控与质量门禁.研发.src.api_monitor:app \
    --host 0.0.0.0 --port 8009 > logs/api_monitor.log 2>&1 &
echo $! > .run/api_monitor.pid
for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8009/health >/dev/null 2>&1 && { echo "[start] 就绪"; curl -s http://127.0.0.1:8009/health; echo; exit 0; }
  sleep 1
done
echo "[start] 健康检查超时" >&2; exit 1
