#!/usr/bin/env bash
# ============================================================
# 启动 HTTP 服务（默认 8033 端口），等待 /health 就绪
# 用法：bash 部署/start_api.sh
# ============================================================
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# 读取环境变量（存在 .env 时）
if [ -f 部署/.env ]; then
  set -a
  # shellcheck disable=SC1091
  . 部署/.env
  set +a
fi

PORT="${WO033_API_PORT:-8033}"
HOST="${WO033_API_HOST:-0.0.0.0}"
LOG="$ROOT/data/logs/api.log"
PID_FILE="$ROOT/data/logs/api.pid"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || command -v python)}"

mkdir -p "$ROOT/data/logs"
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "API 已在运行 PID=$(cat "$PID_FILE")  http://127.0.0.1:$PORT"
  exit 0
fi

echo "==> 启动 uvicorn :$PORT"
PYTHONPATH=研发/src nohup "$PYTHON_BIN" -m uvicorn wo033.api.server:app \
  --host "$HOST" --port "$PORT" --workers 1 > "$LOG" 2>&1 &
echo $! > "$PID_FILE"

for i in $(seq 1 60); do
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    echo "API 启动成功: http://127.0.0.1:$PORT  文档: http://127.0.0.1:$PORT/docs  PID=$(cat "$PID_FILE")"
    exit 0
  fi
  sleep 1
done
echo "API 启动失败（60s 未就绪），日志尾部："
tail -30 "$LOG" || true
exit 1
