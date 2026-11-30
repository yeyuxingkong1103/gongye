#!/usr/bin/env bash
# =============================================================================
# 工单05 停止脚本：读取 PID 优雅停止 → 超时强杀 → 状态确认
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/05_部署/logs"
PID_FILE="$LOG_DIR/eval_api.pid"
LOG_FILE="$LOG_DIR/eval_api.log"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

if [ ! -f "$PID_FILE" ]; then
    log "未找到 PID 文件，服务可能未启动"
    exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
    log "PID=$PID 进程不存在，清理 PID 文件"
    rm -f "$PID_FILE"
    exit 0
fi

# ---------- 1. 优雅停止 ----------
log "发送 SIGTERM 到 PID=$PID"
kill -TERM "$PID"

# ---------- 2. 等待最多10秒 ----------
for i in 1 2 3 4 5 6 7 8 9 10; do
    if ! kill -0 "$PID" 2>/dev/null; then
        log "进程已优雅退出"
        rm -f "$PID_FILE"
        exit 0
    fi
    sleep 1
done

# ---------- 3. 超时强杀 ----------
log "优雅停止超时，发送 SIGKILL"
kill -KILL "$PID" 2>/dev/null || true
sleep 1
if kill -0 "$PID" 2>/dev/null; then
    log "错误：进程仍存活，请人工检查"
    exit 1
fi
rm -f "$PID_FILE"
log "服务已停止"
