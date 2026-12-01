#!/usr/bin/env bash
# =============================================================================
# 备份脚本：中间件数据 + 向量索引 + 配置（保留 7 天）
# 用法：bash deploy/backup.sh
# =============================================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
BACKUP_DIR="${IA_BACKUP_DIR:-$PROJECT_ROOT/storage/backups}"
STAMP="$(date +%Y%m%d_%H%M%S)"
DEST="$BACKUP_DIR/$STAMP"
mkdir -p "$DEST"

set -a; [[ -f .env ]] && source .env; set +a

log() { echo -e "\033[1;32m[backup]\033[0m $*"; }
warn() { echo -e "\033[1;33m[warn]\033[0m $*"; }

log "备份目录：$DEST"

# 1) MySQL（主数据）
if command -v mysqldump >/dev/null 2>&1 && [[ -n "${MYSQL_DSN:-}" ]]; then
  log "导出 MySQL..."
  mysqldump --single-transaction --quick \
    -h "${MYSQL_HOST:-mysql}" -u "${MYSQL_USER:-ia}" -p"${MYSQL_PASSWORD:-ia}" \
    "${MYSQL_DATABASE:-industrial_agent}" > "$DEST/mysql.sql" || warn "MySQL 备份失败"
else
  warn "未找到 mysqldump 或 MYSQL_DSN，跳过 MySQL"
fi

# 2) MongoDB（文档）
if command -v mongodump >/dev/null 2>&1 && [[ -n "${MONGO_URI:-}" ]]; then
  log "导出 MongoDB..."
  mongodump --uri "$MONGO_URI" --out "$DEST/mongo" || warn "MongoDB 备份失败"
else
  warn "未找到 mongodump / MONGO_URI，跳过 MongoDB"
fi

# 3) 向量索引与图谱（文件级快照）
log "打包向量索引 / 图谱 / 解析产物..."
tar -czf "$DEST/index.tar.gz" storage/index storage/graph.json storage/graph.cypher 2>/dev/null || true

# 4) 配置（不含密钥）
log "打包配置..."
tar -czf "$DEST/config.tar.gz" configs deploy/.env.example requirements.txt 2>/dev/null || true

# 5) 清理 7 天前备份
find "$BACKUP_DIR" -maxdepth 1 -type d -mtime +7 -exec rm -rf {} \; 2>/dev/null || true

log "备份完成：$(du -sh "$DEST" | cut -f1)"
