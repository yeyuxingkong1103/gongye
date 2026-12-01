#!/usr/bin/env bash
# 工单06 · B4 数据恢复 / 迁移脚本（幂等、带日志）
# 用法：
#   bash deploy/webapp_restore.sh [备份目录名或路径] [业务导出JSON路径]
# 流程：校验 SHA256SUMS → 停服务 → 整库恢复（旧库另存）→ 可选增量导入 → 启动。
# 未指定备份目录时使用 LATEST 指针。恢复前必须先停服务，避免写库冲突。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="$ROOT/coding/webapp"
LOG="$ROOT/logs/webapp-restore.log"
BACKUP_DIR="${APP_BACKUP_DIR:-$ROOT/deploy/backups/webapp}"
PYTHON="${PYTHON:-python3}"
mkdir -p "$ROOT/logs"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

TARGET="${1:-}"
if [ -z "$TARGET" ]; then
  [ -f "$BACKUP_DIR/LATEST" ] || { log "ERROR 无 LATEST 指针，请指定备份目录"; exit 1; }
  TARGET="$(cat "$BACKUP_DIR/LATEST")"
fi
# 支持传目录名（相对备份根目录）或绝对路径
case "$TARGET" in
  /*|*:*) SRC="$TARGET" ;;
  *) SRC="$BACKUP_DIR/$TARGET" ;;
esac
[ -d "$SRC" ] || { log "ERROR 备份目录不存在：$SRC"; exit 1; }
EXPORT_JSON="${2:-}"
log "=== restore start src=$SRC export=${EXPORT_JSON:-none} ==="

cd "$APP_DIR"
VERIFY="$(APP_BACKUP_DIR="$BACKUP_DIR" "$PYTHON" data_backup.py verify "$SRC")" \
  || { log "ERROR 备份校验命令执行失败"; exit 1; }
echo "$VERIFY" | grep -q '"ok": true' \
  || { log "ERROR 备份校验未通过，中止恢复：$VERIFY"; exit 1; }
log "verify ok: $(echo "$VERIFY" | tr -d '\n' | cut -c1-240)"

bash "$ROOT/deploy/webapp_stop.sh" >> "$LOG" 2>&1 || log "WARN 停止脚本返回非零（可能本就未运行）"

RESTORE="$(APP_BACKUP_DIR="$BACKUP_DIR" "$PYTHON" data_backup.py restore "$SRC")" \
  || { log "ERROR 整库恢复失败"; exit 1; }
echo "$RESTORE" | grep -q '"ok": true' \
  || { log "ERROR 恢复结果异常：$RESTORE"; exit 1; }
log "restore: $(echo "$RESTORE" | tr -d '\n' | cut -c1-300)"

if [ -n "$EXPORT_JSON" ]; then
  IMPORT="$(APP_BACKUP_DIR="$BACKUP_DIR" "$PYTHON" data_backup.py import "$EXPORT_JSON")" \
    || { log "ERROR 业务导入失败"; exit 1; }
  echo "$IMPORT" | grep -q '"ok": true' \
    || { log "ERROR 业务导入校验失败：$IMPORT"; exit 1; }
  log "import: $(echo "$IMPORT" | tr -d '\n' | cut -c1-300)"
fi

bash "$ROOT/deploy/webapp_start.sh" >> "$LOG" 2>&1 || log "WARN 启动脚本返回非零，请检查日志"
log "=== restore done ==="
