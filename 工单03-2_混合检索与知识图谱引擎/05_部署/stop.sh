#!/usr/bin/env bash
# =============================================================================
# 工单03-2 停止脚本：读取 PID 优雅停止 + 超时强杀 + 状态确认
# 用法：bash 05_部署/stop.sh
# =============================================================================
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$BASE/05_部署/api_server.pid"

if [[ ! -f "$PID_FILE" ]]; then
    echo "[停止] 未找到 PID 文件，服务可能未运行"
    exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
    echo "[停止] 进程 $PID 已不存在，清理 PID 文件"
    rm -f "$PID_FILE"
    exit 0
fi

echo "[停止] 发送 TERM 信号到 PID=$PID"
kill "$PID" 2>/dev/null || true

# --- 最多等待 10 秒优雅退出 ---
for _ in $(seq 1 10); do
    if ! kill -0 "$PID" 2>/dev/null; then
        echo "[停止] 服务已优雅退出"
        rm -f "$PID_FILE"
        exit 0
    fi
    sleep 1
done

# --- 超时强杀 ---
echo "[停止] 优雅退出超时，发送 KILL 强制结束"
kill -9 "$PID" 2>/dev/null || true
sleep 1

if kill -0 "$PID" 2>/dev/null; then
    echo "[ERROR] 进程 $PID 仍存活，请人工检查" >&2
    exit 1
fi

rm -f "$PID_FILE"
echo "[停止] 服务已停止，PID 文件已清理"
