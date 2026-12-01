#!/usr/bin/env bash
# =============================================================================
# 停止脚本：优雅停止 API / Web，超时后强制结束
# 用法：bash deploy/stop.sh
# =============================================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$PROJECT_ROOT/storage/run"

log() { echo -e "\033[1;32m[stop]\033[0m $*"; }

stop_pid() {
  local name="$1" pidfile="$2"
  [[ -f "$pidfile" ]] || { log "$name 未运行"; return; }
  local pid; pid="$(cat "$pidfile")"
  if ! kill -0 "$pid" 2>/dev/null; then
    log "$name 进程不存在，清理 PID 文件"; rm -f "$pidfile"; return
  fi
  log "停止 $name (pid=$pid)"
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  if kill -0 "$pid" 2>/dev/null; then
    log "$name 未在 20s 内退出，强制结束"
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
}

stop_pid "Streamlit" "$RUN_DIR/web.pid"
stop_pid "API" "$RUN_DIR/api.pid"
log "全部服务已停止"
