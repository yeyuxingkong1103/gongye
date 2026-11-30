#!/usr/bin/env bash
# =============================================================================
# 工单04 停止脚本：读取 PID 优雅停止 + 超时强杀 + 状态确认
# 用法：bash 05_部署/stop.sh
# =============================================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$BASE_DIR/logs/app.pid"
LOG_FILE="$BASE_DIR/logs/app.log"
COMPOSE_FILE="$BASE_DIR/02_研发/docker-compose.yml"
TIMEOUT=15

mkdir -p "$BASE_DIR/logs"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

if [[ ! -f "$PID_FILE" ]]; then
    log "未找到 PID 文件 $PID_FILE，服务可能未运行。"
    exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
    log "PID=$PID 进程已不存在，清理 PID 文件。"
    rm -f "$PID_FILE"
    exit 0
fi

# --- 1. 优雅停止 SIGTERM ---
log "发送 SIGTERM 优雅停止 PID=$PID ..."
kill -TERM "$PID" 2>/dev/null || true

# --- 2. 超时等待（每 1 秒检查一次） ---
for i in $(seq 1 "$TIMEOUT"); do
    if ! kill -0 "$PID" 2>/dev/null; then
        log "进程已优雅退出（等待 ${i}s）。"
        rm -f "$PID_FILE"
        break
    fi
    sleep 1
done

# --- 3. 超时强杀 SIGKILL ---
if kill -0 "$PID" 2>/dev/null; then
    log "WARN: ${TIMEOUT}s 内未退出，发送 SIGKILL 强制停止 PID=$PID"
    kill -KILL "$PID" 2>/dev/null || true
    sleep 1
    rm -f "$PID_FILE"
fi

# --- 4. 停止容器编排（若 Docker 可用） ---
if command -v docker >/dev/null 2>&1; then
    log "停止 Docker Compose 编排..."
    docker compose -f "$COMPOSE_FILE" down >>"$LOG_FILE" 2>&1 || log "WARN: Compose 停止失败，请人工检查。"
fi

# --- 5. 状态确认 ---
if [[ -f "$PID_FILE" ]] || kill -0 "$PID" 2>/dev/null; then
    log "ERROR: 停止失败，请检查 $LOG_FILE"
    exit 1
fi
log "[完成] 服务已停止，PID 文件已清理。"
