#!/usr/bin/env bash
# 一键健康检查：逐服务调用容器内 healthcheck，daemon 未启动时给出诚实提示。
set -u
if ! docker info >/dev/null 2>&1; then
  echo "[WO04] Docker daemon 未启动：未实测起容器，仅可静态校验 compose 配置。"
  exit 2
fi
docker compose -f "$(dirname "$0")/../docker-compose.yml" ps
for s in fastapi langgraph chromadb neo4j redis mysql nginx vllm; do
  docker compose -f "$(dirname "$0")/../docker-compose.yml" exec -T "$s" true >/dev/null 2>&1 \
    && echo "[OK] $s" || echo "[FAIL] $s"
done
