#!/usr/bin/env bash
# =============================================================================
# 工单03-1 停止脚本：读取PID优雅停止 + 超时强杀 + 状态确认
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
LOG_DIR="$WORK_DIR/05_部署/logs"
PID_FILE="$LOG_DIR/server.pid"
SERVER_LOG="$LOG_DIR/server.log"
MAX_WAIT=10

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$SERVER_LOG"; }

if [[ ! -f "$PID_FILE" ]]; then
    log "未找到 PID 文件 $PID_FILE，服务可能未启动。"
    exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
    log "PID=$PID 对应进程不存在，清理 PID 文件。"
    rm -f "$PID_FILE"
    exit 0
fi

# ---------- 优雅停止 ----------
log "发送 SIGTERM 到 PID=$PID ..."
kill -TERM "$PID" 2>/dev/null || true

WAITED=0
while kill -0 "$PID" 2>/dev/null && [[ $WAITED -lt $MAX_WAIT ]]; do
    sleep 1
    WAITED=$((WAITED + 1))
done

# ---------- 超时强杀 ----------
if kill -0 "$PID" 2>/dev/null; then
    log "等待 ${MAX_WAIT}s 后进程仍在，发送 SIGKILL 强制停止。"
    kill -KILL "$PID" 2>/dev/null || true
    sleep 1
fi

# ---------- 状态确认 ----------
if kill -0 "$PID" 2>/dev/null; then
    log "错误：PID=$PID 仍无法停止，请人工检查。"
    exit 1
fi

rm -f "$PID_FILE"
log "服务已停止，PID文件已清理。"
