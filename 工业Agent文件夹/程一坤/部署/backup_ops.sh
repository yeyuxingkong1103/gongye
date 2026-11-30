#!/usr/bin/env bash
# =============================================================================
# 数据备份与恢复脚本（MySQL / Milvus / Neo4j / Mongo / Redis / 配置）
# 备份：./backup_ops.sh backup → backups/<日期时间>/ 全量快照 + manifest.json
# 恢复：./backup_ops.sh restore backups/<日期时间>/ （恢复前强制二次确认）
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"
COMPOSE="docker compose -f docker-compose.yml --env-file .env"
TS=$(date +%Y%m%d_%H%M%S)
DEST="backups/$TS"
mkdir -p "$DEST"

backup() {
  echo "[1/6] MySQL 逻辑备份..."
  $COMPOSE exec -T mysql sh -c 'exec mysql -uroot -p"$MYSQL_ROOT_PASSWORD" industrial_agent' \
    | gzip > "$DEST/mysql_industrial_agent.sql.gz"
  echo "[2/6] Milvus 向量库快照..."
  $COMPOSE exec -T milvus tar czf - /var/lib/milvus > "$DEST/milvus_data.tgz"
  echo "[3/6] Neo4j 图谱备份..."
  $COMPOSE exec -T neo4j tar czf - /data > "$DEST/neo4j_data.tgz"
  echo "[4/6] Mongo 备份..."
  $COMPOSE exec -T mongo sh -c 'mongodump --archive' > "$DEST/mongo.archive"
  echo "[5/6] Redis AOF..."
  $COMPOSE exec -T redis sh -c 'cat /data/appendonly.aof 2>/dev/null' > "$DEST/redis.aof" || true
  echo "[6/6] 配置与知识工程产物..."
  tar czf "$DEST/config_kb.tgz" ../研发/data ../研发/*.py nginx secrets .env.example 2>/dev/null || true
  # manifest：备份清单（含时间/文件/大小/SHA256，供演练记录与完整性校验）
  { echo "backup_at=$(date -Iseconds)"; ls -l "$DEST" | tail -n +2; } > "$DEST/manifest.txt"
  sha256sum "$DEST"/* >> "$DEST/manifest.txt" || true
  echo "✅ 备份完成 → $DEST"
}

restore() {
  SRC="${1:?用法: $0 restore backups/<日期时间>/}"
  echo "⚠️ 即将从 $SRC 覆盖恢复全部数据，输入 yes 继续："
  read -r CONFIRM; [ "$CONFIRM" = "yes" ] || { echo "已取消"; exit 1; }
  $COMPOSE stop agent-diag # 先停应用，防写入竞争
  gunzip -c "$SRC/mysql_industrial_agent.sql.gz" | \
    $COMPOSE exec -T mysql sh -c 'exec mysql -uroot -p"$MYSQL_ROOT_PASSWORD" industrial_agent'
  $COMPOSE exec -T milvus sh -c 'rm -rf /var/lib/milvus/*' || true
  gunzip -c "$SRC/milvus_data.tgz" | $COMPOSE exec -T milvus tar xzf - -C /
  gunzip -c "$SRC/neo4j_data.tgz" | $COMPOSE exec -T neo4j tar xzf - -C /
  $COMPOSE exec -T mongo sh -c 'mongorestore --archive --drop' < "$SRC/mongo.archive" || true
  $COMPOSE start agent-diag
  echo "✅ 恢复完成，请执行 $0 health 校验"
}

case "${1:-help}" in
  backup) backup;;
  restore) restore "${2:-}";;
  *) echo "用法: $0 backup | restore <备份目录>";;
esac
