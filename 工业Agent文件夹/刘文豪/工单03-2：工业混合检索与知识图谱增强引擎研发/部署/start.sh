#!/usr/bin/env bash
# 工单5 启动脚本：起增强检索 API(:8005)
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
mkdir -p "${PROJECT_ROOT}/.run" "${PROJECT_ROOT}/logs"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"
nohup uvicorn 工单5_混合检索与图谱增强.研发.src.api_hybrid:app \
    --host 0.0.0.0 --port 8005 > logs/api_hybrid.log 2>&1 &
echo $! > .run/api_hybrid.pid
for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8005/health >/dev/null 2>&1 && { echo "[start] 就绪"; curl -s http://127.0.0.1:8005/health; echo; exit 0; }
  sleep 1
done
echo "[start] 健康检查超时" >&2; exit 1
