#!/usr/bin/env bash
# 工单04 重启脚本：幂等；支持指定单服务重启，默认全栈滚动重启。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
LOG="$ROOT/deploy/logs/wo4_restart.log"
mkdir -p "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

COMPOSE="docker compose -f docker-compose.wo4.yml --env-file .env"
TARGET="${1:-}"
if [ -n "$TARGET" ]; then
  log "INFO 滚动重启单服务：$TARGET"
  $COMPOSE up -d --no-deps --force-recreate "$TARGET" >>"$LOG" 2>&1
else
  log "INFO 滚动重启全部服务"
  $COMPOSE up -d --force-recreate --remove-orphans >>"$LOG" 2>&1
fi
log "INFO 重启完成：$($COMPOSE ps --format json | grep -o '"Name":"[^"]*"' | wc -l) 个容器运行中"
