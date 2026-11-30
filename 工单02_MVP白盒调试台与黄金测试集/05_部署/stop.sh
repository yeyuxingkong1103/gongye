#!/usr/bin/env bash
# =============================================================================
# 工单02 · 停止脚本 stop.sh
# 用途：读取 PID 优雅停止 + 超时强杀 + 状态确认
# =============================================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="${BASE_DIR}/05_部署/app.pid"
TIMEOUT="${STOP_TIMEOUT:-10}"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

if [ ! -f "${PID_FILE}" ]; then
    log "未找到 PID 文件，服务可能未启动。"
    exit 0
fi

PID="$(cat "${PID_FILE}")"
if ! kill -0 "${PID}" 2>/dev/null; then
    log "进程 ${PID} 已不存在，清理 PID 文件。"
    rm -f "${PID_FILE}"
    exit 0
fi

# ---------- 1. 优雅停止 ----------
log "发送 SIGTERM 到 PID=${PID} ..."
kill -TERM "${PID}" 2>/dev/null || true

# ---------- 2. 等待退出，超时强杀 ----------
elapsed=0
while kill -0 "${PID}" 2>/dev/null && [ "${elapsed}" -lt "${TIMEOUT}" ]; do
    sleep 1
    elapsed=$((elapsed + 1))
done

if kill -0 "${PID}" 2>/dev/null; then
    log "优雅停止超时（${TIMEOUT}s），发送 SIGKILL ..."
    kill -KILL "${PID}" 2>/dev/null || true
    sleep 1
fi

# ---------- 3. 状态确认 ----------
if kill -0 "${PID}" 2>/dev/null; then
    log "错误：进程 ${PID} 仍存活，请人工排查。"
    exit 1
else
    log "服务已停止 (PID=${PID})。"
    rm -f "${PID_FILE}"
fi
