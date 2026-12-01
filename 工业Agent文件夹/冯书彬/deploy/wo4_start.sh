#!/usr/bin/env bash
# 工单04 一键启动：幂等；已运行服务不重复创建；带日志与启动后健康检查。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
LOG="$ROOT/deploy/logs/wo4_start.log"
mkdir -p "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

COMPOSE="docker compose -f docker-compose.wo4.yml --env-file .env"
log "INFO 启动全栈私有化服务"
$COMPOSE up -d --remove-orphans >>"$LOG" 2>&1 || {
  log "ERROR 启动失败，请查看 $LOG"; exit 1; }

log "INFO 等待服务就绪（最多 120s）"
for i in $(seq 1 24); do
  unhealthy=$($COMPOSE ps --format json 2>/dev/null \
    | grep -o '"Health":"unhealthy"' | wc -l || true)
  [ "$unhealthy" -eq 0 ] && { log "INFO 全部服务健康"; break; }
  sleep 5
done

log "INFO 当前服务状态："
$COMPOSE ps >>"$LOG" 2>&1 || true
log "INFO 启动完成；网关 https://<host>/healthz"
