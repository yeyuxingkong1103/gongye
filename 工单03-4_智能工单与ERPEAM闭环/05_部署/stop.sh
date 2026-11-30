#!/usr/bin/env bash
# ============================================================
# 工单03-4 停止脚本
# 功能：读取 PID 优雅停止 + 超时强杀 + 状态确认
# 用法：bash 05_部署/stop.sh
# 作者：工业设备故障智能诊断与工单管理Agent 项目组
# 日期：2026-11-27
# ============================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$BASE_DIR/.mock_api.pid"

if [[ ! -f "$PID_FILE" ]]; then
  echo "[停止] 未找到 PID 文件，服务可能未启动"
  exit 0
fi

PID="$(cat "$PID_FILE")"
echo "[停止] 目标进程 PID=$PID"

if ! kill -0 "$PID" 2>/dev/null; then
  echo "[停止] 进程不存在，清理 PID 文件"
  rm -f "$PID_FILE"
  exit 0
fi

# --- 优雅停止（最多等待 10 秒） ---
kill "$PID"
for i in $(seq 1 20); do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "[停止] 进程已优雅退出"
    rm -f "$PID_FILE"
    exit 0
  fi
  sleep 0.5
done

# --- 超时强杀 ---
echo "[停止] 优雅停止超时，发送 SIGKILL"
kill -9 "$PID" 2>/dev/null || true
sleep 1
if kill -0 "$PID" 2>/dev/null; then
  echo "[停止] 错误: 进程仍存活，请人工检查"
  exit 1
fi

rm -f "$PID_FILE"
echo "[停止] 服务已确认停止"
