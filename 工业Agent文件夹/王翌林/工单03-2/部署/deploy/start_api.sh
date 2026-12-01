#!/usr/bin/env bash
# 启动 HTTP 服务（默认 8032 端口，graphrag 配置）
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
PORT="${WO32_API_PORT:-8032}"
CONFIG_NAME="${WO32_API_CONFIG:-graphrag}"
LOG="$ROOT/logs/api.log"
PID_FILE="$ROOT/logs/api.pid"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || command -v python)}"

mkdir -p "$ROOT/logs"
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "API 已在运行 PID=$(cat "$PID_FILE")"
  exit 0
fi
PYTHONPATH=研发/src WO32_API_CONFIG="$CONFIG_NAME" nohup "$PYTHON_BIN" -m uvicorn \
  wo032.api.server:app --host 0.0.0.0 --port "$PORT" > "$LOG" 2>&1 &
echo $! > "$PID_FILE"
# 模型加载需要时间：最多等待 60s
for i in $(seq 1 60); do
  if curl -s -m 2 "http://127.0.0.1:$PORT/health" >/dev/null; then
    echo "API 启动成功: http://127.0.0.1:$PORT  config=$CONFIG_NAME PID=$(cat "$PID_FILE")"
    exit 0
  fi
  sleep 1
done
echo "API 启动失败（等待 60s 未就绪），请查看 $LOG"; tail -20 "$LOG"; exit 1
