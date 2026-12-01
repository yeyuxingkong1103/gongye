#!/usr/bin/env bash
# 工单03 全链路停止脚本（幂等、带日志）
set -uo pipefail
BASE="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$BASE/deploy/logs/start_wo3.log"
mkdir -p "$BASE/deploy/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
log "=== 停止工单03全链路 ==="
# 全链路为批量离线脚本，无常驻进程；清理可能遗留的 Python 子进程
if command -v tasklist >/dev/null 2>&1; then
  log "Windows 环境：无持续驻留服务，跳过进程终止"
else
  pgrep -f "wo3_" >/dev/null 2>&1 && pkill -f "wo3_" && log "已终止残留 wo3 进程" || log "无残留进程（幂等）"
fi
