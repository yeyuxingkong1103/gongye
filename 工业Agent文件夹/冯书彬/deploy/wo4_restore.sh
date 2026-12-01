#!/usr/bin/env bash
# 工单04 恢复脚本：从指定备份时间戳恢复；先校验 SHA256SUMS，失败即中止。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
LOG="$ROOT/deploy/logs/wo4_restore.log"
mkdir -p "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

STAMP="${1:-}"
[ -z "$STAMP" ] && STAMP="$(cat "$ROOT/deploy/backups/LATEST" 2>/dev/null || true)"
[ -z "$STAMP" ] && { log "ERROR 未指定备份且无 LATEST 标记"; exit 1; }

SRC="$ROOT/deploy/backups/$STAMP"
[ -d "$SRC" ] || { log "ERROR 备份目录不存在：$SRC"; exit 1; }
log "INFO 从 $SRC 恢复"

(cd "$SRC" && sha256sum -c SHA256SUMS) >>"$LOG" 2>&1 \
  || { log "ERROR 校验失败，中止恢复"; exit 1; }
log "INFO 校验通过"

COMPOSE="docker compose -f docker-compose.wo4.yml --env-file .env"
[ -f "$SRC/mysql.sql" ] && {
  $COMPOSE exec -T mysql mysql -uroot -p"${MYSQL_ROOT_PASSWORD:-}" \
    < "$SRC/mysql.sql" >>"$LOG" 2>&1 && log "INFO MySQL 恢复完成"
}
[ -f "$SRC/kb_assets.tar.gz" ] && {
  tar -xzf "$SRC/kb_assets.tar.gz" -C "$ROOT/test" >>"$LOG" 2>&1 \
    && log "INFO 知识库恢复完成"
}
log "INFO 恢复完成，建议执行 ./wo4_healthcheck.sh"
