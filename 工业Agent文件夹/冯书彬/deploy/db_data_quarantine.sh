#!/usr/bin/env bash
# S3 阶段 A：db_data 物理冷备隔离入口（幂等、带日志、零删除）
# 用法: bash deploy/db_data_quarantine.sh        # 真实执行（纯移动、可逆）
#       DRY_RUN=1 bash deploy/db_data_quarantine.sh   # 只盘点不移动
# 说明: 具体逻辑在 coding/s3_db_data_quarantine.py（DbDataQuarantine 类），
#       本脚本仅负责环境变量、日志落盘与退出码，重复执行安全幂等。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$ROOT/logs/db_data_quarantine.log"
PYTHON="${PYTHON:-python}"
mkdir -p "$ROOT/logs"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }

log "=== S3 phase A start (zero-delete, reversible) ==="
ARGS=()
[ "${DRY_RUN:-0}" = "1" ] && ARGS+=("--dry-run")

if OUT="$("$PYTHON" "$ROOT/coding/s3_db_data_quarantine.py" --root "$ROOT" "${ARGS[@]}" 2>&1)"; then
  printf '%s\n' "$OUT" | tee -a "$LOG"
  log "=== S3 phase A done (exit 0) ==="
else
  RC=$?
  printf '%s\n' "$OUT" | tee -a "$LOG"
  log "=== S3 phase A FAILED (exit $RC) — 未删除任何文件 ==="
  exit "$RC"
fi
