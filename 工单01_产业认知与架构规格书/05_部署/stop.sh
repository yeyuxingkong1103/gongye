#!/usr/bin/env bash
# =============================================================================
# 工单01 停止脚本：读取 PID → 优雅停止 → 超时强杀 → 状态确认
# 兼容 POSIX kill（Git Bash/WSL）与 Windows taskkill（原生 Python 进程）。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="${SCRIPT_DIR}/gongdan01.pid"

if [[ ! -f "${PID_FILE}" ]]; then
    echo "PID 文件不存在（${PID_FILE}），服务未启动或已停止"
    exit 0
fi

PID="$(cat "${PID_FILE}")"
if ! kill -0 "${PID}" 2>/dev/null; then
    echo "进程 ${PID} 不存在，清理陈旧 PID 文件"
    rm -f "${PID_FILE}"
    exit 0
fi

# --- 1. 优雅停止（SIGTERM）---
echo "发送 SIGTERM 到进程 ${PID} ..."
kill -TERM "${PID}" 2>/dev/null || taskkill //PID "${PID}" 2>/dev/null || true

# --- 2. 最多等待 10 秒 ---
for i in $(seq 1 10); do
    if ! kill -0 "${PID}" 2>/dev/null; then
        echo "进程已优雅退出"
        rm -f "${PID_FILE}"
        exit 0
    fi
    sleep 1
done

# --- 3. 超时强杀（SIGKILL / taskkill /F）---
echo "优雅停止超时，强制终止进程 ${PID} ..."
kill -KILL "${PID}" 2>/dev/null || taskkill //PID "${PID}" //F 2>/dev/null || true
sleep 1

# --- 4. 状态确认 ---
if kill -0 "${PID}" 2>/dev/null; then
    echo "错误：进程 ${PID} 仍在运行，请人工检查" >&2
    exit 1
else
    echo "进程已停止，PID 文件已清理"
    rm -f "${PID_FILE}"
    exit 0
fi
