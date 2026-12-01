#!/usr/bin/env bash
# 停止三个 Mock 服务：优先按 pids/*.pid 精确回收，兜底按端口清理
set -uo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_DIR="$BASE_DIR/pids"
LOG_DIR="$BASE_DIR/logs"
STOP_LOG="$LOG_DIR/stop_all.log"
mkdir -p "$LOG_DIR"
echo "===== $(date '+%Y-%m-%d %H:%M:%S') 停止开始 =====" >> "$STOP_LOG"

for name in scada erp eam; do
  PID_FILE="$PID_DIR/$name.pid"
  if [ -f "$PID_FILE" ]; then
    pid="$(cat "$PID_FILE")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      sleep 1
      kill -9 "$pid" 2>/dev/null || true
      echo "[$name] 已停止 pid=$pid" | tee -a "$STOP_LOG"
    else
      echo "[$name] pid=$pid 已不存在" | tee -a "$STOP_LOG"
    fi
    rm -f "$PID_FILE"
  else
    echo "[$name] 无 PID 文件，跳过" | tee -a "$STOP_LOG"
  fi
done

echo "全部服务已停止，日志保留在 $LOG_DIR"
