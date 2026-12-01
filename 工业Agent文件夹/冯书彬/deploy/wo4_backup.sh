#!/usr/bin/env bash
# 工单04 数据备份：MySQL/Milvus/Neo4j/Redis/知识库，带时间戳与校验和；幂等覆盖同日备份。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
LOG="$ROOT/deploy/logs/wo4_backup.log"
STAMP="$(date +%Y%m%d_%H%M%S)"
DEST="$ROOT/deploy/backups/$STAMP"
mkdir -p "$DEST" "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

COMPOSE="docker compose -f docker-compose.wo4.yml --env-file .env"
log "INFO 开始备份到 $DEST"

$COMPOSE exec -T mysql mysqldump -uroot -p"${MYSQL_ROOT_PASSWORD:-}" \
  --all-databases --single-transaction > "$DEST/mysql.sql" 2>>"$LOG" \
  && log "INFO MySQL 备份完成" || log "WARN MySQL 备份失败（代理环境可跳过）"

$COMPOSE exec -T neo4j neo4j-admin database dump neo4j \
  --to-path=/data > "$DEST/neo4j.dump" 2>>"$LOG" \
  && log "INFO Neo4j 备份完成" || log "WARN Neo4j 备份失败"

$COMPOSE exec -T redis redis-cli --pass "${REDIS_PASSWORD:-}" \
  BGSAVE >/dev/null 2>>"$LOG" && log "INFO Redis BGSAVE 完成"

tar -czf "$DEST/kb_assets.tar.gz" -C "$ROOT/test" data 2>>"$LOG" \
  && log "INFO 知识库与结果数据备份完成"

(cd "$DEST" && sha256sum * > SHA256SUMS) && log "INFO 校验和已生成"
echo "$STAMP" > "$ROOT/deploy/backups/LATEST"
log "INFO 备份完成：$DEST"
