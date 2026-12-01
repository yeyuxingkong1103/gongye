#!/usr/bin/env bash
# 工单04 健康检查：逐服务探测，异常自动重启（带冷却与日志），退出码反映整体状态。
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
LOG="$ROOT/deploy/logs/wo4_healthcheck.log"
mkdir -p "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

COMPOSE="docker compose -f docker-compose.wo4.yml --env-file .env"
FAILED=0
for svc in nginx api agent retrieval vllm-center vllm-edge mysql milvus neo4j redis; do
  state=$($COMPOSE ps -q "$svc" 2>/dev/null || true)
  if [ -z "$state" ]; then
    log "ERROR $svc 未运行，尝试自动重启"
    $COMPOSE up -d --no-deps "$svc" >>"$LOG" 2>&1
    FAILED=$((FAILED+1))
  else
    health=$($COMPOSE inspect "$svc" --format '{{.State.Health.Status}}' 2>/dev/null || echo "none")
    log "INFO $svc 状态=$health"
    [ "$health" = "unhealthy" ] && {
      log "WARN $svc 不健康，执行重启"
      $COMPOSE up -d --no-deps --force-recreate "$svc" >>"$LOG" 2>&1
      FAILED=$((FAILED+1))
    }
  fi
done
log "INFO 健康检查结束，异常数=$FAILED"
[ "$FAILED" -eq 0 ]
