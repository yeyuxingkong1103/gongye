#!/usr/bin/env bash
# =============================================================================
# 一键 启动/停止/重启/健康检查 脚本（生产运维入口）
# 用法：./deploy_ops.sh start|stop|restart|health|status
# 约定：在 部署/ 目录执行；.env 提供密钥；镜像 Tag 由 CI 构建时绑定 Commit SHA。
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")" # 始终以 部署/ 为工作目录
COMPOSE="docker compose -f docker-compose.yml --env-file .env"

start() {
  echo "[1/4] 拉起数据层（mysql/redis/milvus/neo4j/mongo）..."
  $COMPOSE up -d mysql redis milvus neo4j mongo
  echo "[2/4] 等待数据层健康..."
  $COMPOSE up -d --wait mysql redis milvus neo4j mongo || true
  echo "[3/4] 拉起模型层（vllm-center 72B FP8 / vllm-edge 14B）..."
  $COMPOSE up -d vllm-center vllm-edge
  echo "[4/4] 拉起应用与网关..."
  $COMPOSE up -d --wait agent-diag nginx
  echo "✅ 启动完成。健康检查：$0 health"
}

stop() { $COMPOSE down; echo "✅ 已停止（Volume 保留，数据不丢）"; }
restart() { stop; start; }

health() {
  # 逐服务健康检查：任一失败 exit 1（供巡检与告警对接）
  fail=0
  for svc in vllm-center vllm-edge mysql redis milvus neo4j agent-diag nginx; do
    st=$($COMPOSE ps --format '{{.Service}} {{.Health}}' 2>/dev/null | grep "^$svc" | awk '{print $2}')
    case "$st" in
      healthy|running) echo "✅ $svc";;
      *) echo "❌ $svc ($st)"; fail=1;;
    esac
  done
  # 应用层探针：诊断网关 /health
  code=$(curl -sk -o /dev/null -w '%{http_code}' https://localhost/health || echo 000)
  [ "$code" = "200" ] && echo "✅ gateway /health" || { echo "❌ gateway /health ($code)"; fail=1; }
  exit $fail
}

status() { $COMPOSE ps; }

case "${1:-help}" in
  start) start;;
  stop) stop;;
  restart) restart;;
  health) health;;
  status) status;;
  *) echo "用法: $0 start|stop|restart|health|status";;
esac
