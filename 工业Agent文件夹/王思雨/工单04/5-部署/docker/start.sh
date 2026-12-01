#!/usr/bin/env bash
# 一键启动（Linux）—— 工单04 任务2「一键部署」
# 用法：在项目根目录执行  bash docker/start.sh
set -e
PROJ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJ"

[ -f docker/.env ] || cp docker/.env.example docker/.env && \
  echo "[init] 已生成 docker/.env，请填入 DEEPSEEK_API_KEY（或设 MOCK_LLM=true 离线演示）"

echo "[1/3] 构建并启动全部容器..."
docker compose -f docker/docker-compose.yml --env-file docker/.env up -d --build

echo "[2/3] 等待业务后端健康检查..."
for i in $(seq 1 30); do
  if curl -fsS http://localhost:8000/health >/dev/null 2>&1; then echo "  API 健康 OK"; break; fi
  sleep 3
done

echo "[3/3] 服务入口："
echo "  多端控制台 : http://localhost/"
echo "  业务 API   : http://localhost:8000/docs"
echo "  MVP 调试台 : http://localhost:8501"
