#!/usr/bin/env bash
# 工单06 · B4 数据备份脚本（幂等、带日志）
# 职责：SQLite 在线热备（同内容 5 分钟内跳过）+ 业务数据 JSON 导出，
#       统一落到 deploy/backups/webapp/，写 LATEST 指针与日志。
# 用法：bash deploy/webapp_backup.sh   （可用 APP_BACKUP_DIR / PYTHON 覆盖）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="$ROOT/coding/webapp"
LOG="$ROOT/logs/webapp-backup.log"
BACKUP_DIR="${APP_BACKUP_DIR:-$ROOT/deploy/backups/webapp}"
PYTHON="${PYTHON:-python3}"
mkdir -p "$ROOT/logs" "$BACKUP_DIR"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== backup start dir=$BACKUP_DIR ==="
cd "$APP_DIR"

# 1) 在线热备：幂等，重复执行且源库未变时返回 identical_backup_recent
SNAP="$(APP_BACKUP_DIR="$BACKUP_DIR" "$PYTHON" data_backup.py backup)" \
  || { log "ERROR 热备失败"; exit 1; }
log "snapshot: $(echo "$SNAP" | tr -d '\n' | cut -c1-300)"

# 2) 业务数据导出：用于跨沙箱迁移，每次生成带时间戳的独立文件（不覆盖历史）
EXPORT="$(APP_BACKUP_DIR="$BACKUP_DIR" "$PYTHON" data_backup.py export)" \
  || { log "ERROR 导出失败"; exit 1; }
log "export: $(echo "$EXPORT" | tr -d '\n' | cut -c1-300)"

# 3) 校验最新备份完整性（真实执行 sha256 + PRAGMA integrity_check）
VERIFY="$(APP_BACKUP_DIR="$BACKUP_DIR" "$PYTHON" data_backup.py verify)" \
  || { log "ERROR 校验失败"; exit 1; }
log "verify: $(echo "$VERIFY" | tr -d '\n' | cut -c1-300)"

log "LATEST=$(cat "$BACKUP_DIR/LATEST" 2>/dev/null || echo none)"
log "=== backup done ==="
