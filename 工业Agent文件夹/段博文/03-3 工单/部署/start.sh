#!/usr/bin/env bash
# 03-3 启动脚本：后台运行 FastAPI，写 PID 与日志，并做健康检查
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$ROOT/研发/代码/backend"
LOG_DIR="$ROOT/部署/logs"
PID_FILE="$LOG_DIR/app.pid"
PORT="${APP_PORT:-8023}"
ENV_NAME="industrial-diag-03-3"

mkdir -p "$LOG_DIR"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "服务已在运行，PID=$(cat "$PID_FILE")"
  exit 0
fi

if command -v conda >/dev/null 2>&1; then
  # shellcheck disable=SC1091
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate "$ENV_NAME" 2>/dev/null || true
elif [ -d "$APP_DIR/.venv" ]; then
  # shellcheck disable=SC1091
  source "$APP_DIR/.venv/bin/activate"
fi

cd "$APP_DIR"
nohup python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" \
  >> "$LOG_DIR/app.log" 2>&1 &
echo $! > "$PID_FILE"
echo "已启动 PID=$(cat "$PID_FILE")，端口 $PORT，日志 $LOG_DIR/app.log"

for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
    echo "健康检查通过：http://127.0.0.1:${PORT}/docs"
    exit 0
  fi
  sleep 1
done

echo "健康检查超时，请查看 $LOG_DIR/app.log" >&2
exit 1
