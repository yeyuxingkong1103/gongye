#!/usr/bin/env bash
# ============================================================
# 工单8 启动脚本
#   本地模式（默认）：起 uvicorn 网关 :8100
#   Docker 模式：USE_DOCKER=1 bash start.sh（会执行 docker compose up，需你确认）
# ============================================================
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
mkdir -p "${PROJECT_ROOT}/.run" "${PROJECT_ROOT}/logs"
cd "${PROJECT_ROOT}"

if [ "${USE_DOCKER:-0}" = "1" ]; then
  echo "[start] Docker 模式：docker compose up -d（确认已安装 Docker 且有 GPU）"
  (cd 工单8_私有化部署与推理加速/部署 && docker compose up -d)
  docker compose -f 工单8_私有化部署与推理加速/部署/docker-compose.yml ps
  exit 0
fi

source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
nohup uvicorn 工单8_私有化部署与推理加速.研发.src.gateway:app \
    --host 0.0.0.0 --port 8100 > logs/gateway.log 2>&1 &
echo $! > .run/gateway.pid
for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8100/health >/dev/null 2>&1 && { echo "[start] 就绪"; curl -s http://127.0.0.1:8100/health; echo; exit 0; }
  sleep 1
done
echo "[start] 健康检查超时" >&2; exit 1
