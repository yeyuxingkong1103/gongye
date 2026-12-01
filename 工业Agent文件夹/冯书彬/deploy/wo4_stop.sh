#!/usr/bin/env bash
# 工单04 一键停止：幂等；不删除数据卷，保证业务数据不丢失。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
LOG="$ROOT/deploy/logs/wo4_stop.log"
mkdir -p "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

COMPOSE="docker compose -f docker-compose.wo4.yml --env-file .env"
log "INFO 停止全栈服务（保留数据卷）"
$COMPOSE down --remove-orphans >>"$LOG" 2>&1 \
  && log "INFO 停止完成" \
  || { log "ERROR 停止失败"; exit 1; }
