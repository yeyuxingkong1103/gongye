#!/usr/bin/env bash
# 工单06 · 停止 Web 应用（幂等、带日志）
# 只终止本脚本记录的 PID，不影响其他服务；无 PID 文件时直接成功返回。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$ROOT/logs/webapp.log"
PID_FILE="$ROOT/logs/webapp.pid"
mkdir -p "$ROOT/logs"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== stop request ==="
if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    log "stopped pid=$PID"
  else
    log "pid=$PID 已不存在，无需终止"
  fi
  rm -f "$PID_FILE"
else
  log "未找到 PID 文件，无需停止（幂等）"
fi
log "=== stop done ==="
