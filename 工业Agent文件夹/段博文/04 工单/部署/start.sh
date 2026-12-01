#!/usr/bin/env bash
# 工单04 启动脚本：拉起全部已编排服务并等待 API 健康
set -euo pipefail
cd "$(dirname "$0")"

docker compose up -d
echo "等待 agent-api 健康..."
for i in $(seq 1 40); do
  if curl -fsS http://127.0.0.1:8034/health >/dev/null 2>&1; then
    echo "启动完成：http://127.0.0.1/console/"
    exit 0
  fi
  sleep 3
done
echo "启动超时，请执行：docker compose logs --tail=100 agent-api"; exit 1
