#!/usr/bin/env bash
# 工单4 启动脚本：执行知识工程流水线 + 起知识查询 API(:8004)
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
mkdir -p "${PROJECT_ROOT}/.run" "${PROJECT_ROOT}/logs"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"
echo "[start] 构建知识资产"
python 工单4_多模态知识工程/研发/src/knowledge_pipeline.py > logs/kb_build.log 2>&1 || true
echo "[start] 启动知识查询 API :8004"
nohup uvicorn 工单4_多模态知识工程.研发.src.api_knowledge:app \
    --host 0.0.0.0 --port 8004 > logs/api_knowledge.log 2>&1 &
echo $! > .run/api_knowledge.pid
for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8004/health >/dev/null 2>&1 && { echo "[start] 就绪"; curl -s http://127.0.0.1:8004/health; echo; exit 0; }
  sleep 1
done
echo "[start] 健康检查超时" >&2; exit 1
