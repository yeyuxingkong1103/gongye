#!/usr/bin/env bash
#
# 结束脚本：工单03-3 诊断Agent API 服务
# 功能：读取 PID 优雅停止 + 超时强杀 + 状态确认
# 用法：bash stop.sh
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/service.pid"

if [ ! -f "$PID_FILE" ]; then
  echo "未找到 PID 文件，服务可能未启动"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
  echo "进程 $PID 不存在，清理 PID 文件"
  rm -f "$PID_FILE"
  exit 0
fi

echo "优雅停止服务 PID=$PID ..."
kill "$PID"

# 等待最多 5 秒
for i in $(seq 1 5); do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "服务已停止"
    rm -f "$PID_FILE"
    exit 0
  fi
  sleep 1
done

# 超时强杀
echo "超时，强制终止 PID=$PID"
kill -9 "$PID" 2>/dev/null || true
rm -f "$PID_FILE"
echo "服务已强制停止"
