#!/usr/bin/env bash
# 工单02 MVP 白盒调试台停止脚本（幂等、带日志、Windows Git Bash 兼容）
set -uo pipefail
BASE="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$BASE/deploy/logs/start_mvp.log"
mkdir -p "$BASE/deploy/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
log "=== 停止 MVP 白盒调试台 ==="
PIDS="$(ps -ef 2>/dev/null | grep -i "[a]pp_mvp_debugger" | grep -i "streamlit" | awk '{print $2}')"
if [ -n "$PIDS" ]; then
  for pid in $PIDS; do kill "$pid" 2>/dev/null && log "已停止进程 $pid"; done
else
  log "无运行中的调试台进程（幂等）"
fi
