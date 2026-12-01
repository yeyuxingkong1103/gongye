#!/usr/bin/env bash
# =============================================================================
# 恢复脚本（需先停止服务）
# 用法：bash deploy/restore.sh storage/backups/20261127_120000
# =============================================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
SRC="${1:-}"
[[ -d "$SRC" ]] || { echo "用法：bash deploy/restore.sh <备份目录>"; exit 1; }

log() { echo -e "\033[1;32m[restore]\033[0m $*"; }
warn() { echo -e "\033[1;33m[warn]\033[0m $*"; }

set -a; [[ -f .env ]] && source .env; set +a

if [[ -f storage/run/api.pid ]] && kill -0 "$(cat storage/run/api.pid)" 2>/dev/null; then
  echo "请先执行 deploy/stop.sh 停止服务"; exit 1
fi

if [[ -f "$SRC/mysql.sql" ]]; then
  log "恢复 MySQL..."
  mysql -h "${MYSQL_HOST:-mysql}" -u "${MYSQL_USER:-ia}" -p"${MYSQL_PASSWORD:-ia}" \
    "${MYSQL_DATABASE:-industrial_agent}" < "$SRC/mysql.sql" || warn "MySQL 恢复失败"
fi

if [[ -d "$SRC/mongo" ]]; then
  log "恢复 MongoDB..."
  mongorestore --uri "${MONGO_URI:-mongodb://mongo:27017/industrial_agent}" "$SRC/mongo" \
    || warn "MongoDB 恢复失败"
fi

if [[ -f "$SRC/index.tar.gz" ]]; then
  log "恢复向量索引..."
  tar -xzf "$SRC/index.tar.gz" -C "$PROJECT_ROOT"
fi

log "恢复完成，请执行 deploy/start.sh 并检查 /health"
