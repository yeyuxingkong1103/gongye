#!/usr/bin/env bash
# S3 阶段 B · T04 到期销毁脚本（D4 保留期到期后才允许 --apply）
# 默认 dry-run：只打印将处置的路径，不做任何删除。
# 铁律：绝不 rm -rf；仅调用系统回收站命令（gio trash / trash-put），
#       找不到回收站命令即拒绝执行；只针对写死的一个明确目录。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="$ROOT/deploy/backups/db_data_20261130_191242"
LOG="$ROOT/logs/db_data_purge.log"
DUE="2026-12-30 19:12:42"
MODE="dry-run"

mkdir -p "$ROOT/logs"
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }

case "${1:-}" in
  --apply) MODE="apply" ;;
  ""|--dry-run) MODE="dry-run" ;;
  *) log "ERROR unknown argument: $1 (use --dry-run or --apply)"; exit 1 ;;
esac

log "PURGE start mode=$MODE due=$DUE target=$TARGET"

# 幂等：目标已不存在则直接返回成功，不重复动作。
if [ ! -e "$TARGET" ]; then
  log "IDEMPOTENT target already absent, nothing to do"
  exit 0
fi

FILES="$(find "$TARGET" -type f | wc -l)"
BYTES="$(du -sb "$TARGET" | cut -f1)"
log "TARGET files=$FILES bytes=$BYTES"

if [ "$MODE" = "dry-run" ]; then
  log "DRY-RUN would send ENTIRE directory to recycle bin: $TARGET"
  log "DRY-RUN no deletion performed (exit 0)"
  exit 0
fi

# --apply 的三重硬闸门：到期时间、二次确认环境变量、回收站命令可用。
NOW="$(date '+%Y-%m-%d %H:%M:%S')"
if [[ "$NOW" < "$DUE" ]]; then
  log "ABORT retention not expired: now=$NOW due=$DUE (use --dry-run)"
  exit 2
fi
if [ "${S3_PURGE_CONFIRM:-}" != "YES_DESTROY_AFTER_RETENTION" ]; then
  log "ABORT requires S3_PURGE_CONFIRM=YES_DESTROY_AFTER_RETENTION"
  exit 3
fi

TRASH=""
if command -v gio >/dev/null 2>&1; then TRASH="gio trash"
elif command -v trash-put >/dev/null 2>&1; then TRASH="trash-put"
else
  log "ABORT no recycle-bin command (gio/trash-put); refusing rm"
  exit 4
fi
log "TRASH command: $TRASH"

# 只处置写死的单一目录，不使用通配符、不递归拼接路径。
$TRASH -- "$TARGET"
log "PURGE done target sent to recycle bin (recoverable per OS policy)"
[ ! -e "$TARGET" ] && log "VERIFY target absent: OK" || log "VERIFY target STILL exists"
