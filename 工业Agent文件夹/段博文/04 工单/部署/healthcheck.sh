#!/usr/bin/env bash
# 工单04 健康检查：API / 前端 / 容器状态 / 关键依赖
set -uo pipefail
cd "$(dirname "$0")"
fail=0

check_http() {
  local name="$1" url="$2"
  if curl -fsS -m 5 "$url" >/dev/null 2>&1; then
    echo "PASS  $name  $url"
  else
    echo "FAIL  $name  $url"; fail=1
  fi
}

check_http "API 健康"     "http://127.0.0.1:8034/health"
check_http "多端控制台"   "http://127.0.0.1/console/"
check_http "Prometheus"   "http://127.0.0.1:9090/-/healthy"

echo "----- 容器状态 -----"
docker compose ps || fail=1

echo "----- 关键依赖（可选） -----"
for svc in redis mysql neo4j milvus; do
  if docker compose ps --status running --services 2>/dev/null | grep -qx "$svc"; then
    echo "UP    $svc"
  else
    echo "DOWN  $svc（若未启用可忽略）"
  fi
done

exit "$fail"
