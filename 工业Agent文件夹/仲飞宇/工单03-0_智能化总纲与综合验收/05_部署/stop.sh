#!/usr/bin/env bash
# =============================================================================
# 工单03-0 停止脚本：读取PID优雅停止 + 超时强杀 + 状态确认
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
PID_FILE="$ROOT_DIR/logs/mock_api.pid"
HEALTH_URL="http://127.0.0.1:18080/health"

if [ ! -f "$PID_FILE" ]; then
  echo "未找到 PID 文件：$PID_FILE，服务可能未启动"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
  echo "PID=$PID 进程不存在，清理 PID 文件"
  rm -f "$PID_FILE"
  exit 0
fi

# --- 1. 优雅停止（TERM），最多等待 10 秒 ---
echo "发送 TERM 信号到 PID=$PID ..."
kill -TERM "$PID" 2>/dev/null || true
for i in 1 2 3 4 5 6 7 8 9 10; do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "进程已优雅退出"
    rm -f "$PID_FILE"
    break
  fi
  sleep 1
done

# --- 2. 超时强杀 ---
if kill -0 "$PID" 2>/dev/null; then
  echo "优雅停止超时，发送 KILL 信号"
  kill -KILL "$PID" 2>/dev/null || true
  sleep 1
  rm -f "$PID_FILE"
fi

# --- 3. 状态确认 ---
if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
  echo "警告：健康检查仍有响应，可能存在其他监听进程" >&2
  exit 1
fi
echo "停止完成，服务已不可访问：$HEALTH_URL"
