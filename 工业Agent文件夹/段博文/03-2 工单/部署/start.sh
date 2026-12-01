#!/usr/bin/env bash
# 启动 03-2 演示服务（后台运行，PID 与日志写入 部署/logs）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$ROOT/研发/代码"
LOG_DIR="$ROOT/部署/logs"
mkdir -p "$LOG_DIR"

if command -v conda >/dev/null 2>&1; then
  # shellcheck disable=SC1091
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate industrial-rag 2>/dev/null || true
elif [ -d "$APP_DIR/.venv" ]; then
  # shellcheck disable=SC1091
  source "$APP_DIR/.venv/bin/activate"
fi

cd "$APP_DIR"
if [ ! -f "data/kb/golden_set.json" ]; then
  echo "缺少知识快照 data/kb/golden_set.json，请先执行 install.sh"
  exit 1
fi

if [ -f "$LOG_DIR/app.pid" ] && kill -0 "$(cat "$LOG_DIR/app.pid")" 2>/dev/null; then
  echo "服务已在运行，PID=$(cat "$LOG_DIR/app.pid")"
  exit 0
fi

nohup python -m uvicorn retrieval_engine.api.app:app --host 0.0.0.0 --port 8032 \
  >> "$LOG_DIR/app.log" 2>&1 &
echo $! > "$LOG_DIR/app.pid"
echo "已启动，PID=$(cat "$LOG_DIR/app.pid")，日志：$LOG_DIR/app.log"

for _ in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8032/api/health >/dev/null 2>&1; then
    echo "健康检查通过：http://127.0.0.1:8032"
    exit 0
  fi
  sleep 1
done
echo "启动超时，请查看 $LOG_DIR/app.log"
exit 1
