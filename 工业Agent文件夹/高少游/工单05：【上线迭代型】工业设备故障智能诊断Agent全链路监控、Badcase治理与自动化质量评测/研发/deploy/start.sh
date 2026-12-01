#!/usr/bin/env bash
# IFD-Agent Linux 启动脚本
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$(dirname "$ROOT")"; fi
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$ROOT/研发"; fi
cd "$ROOT"
ENV_NAME="${ENV_NAME:-ifd-agent}"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"
mkdir -p logs
if [ "${USE_DOCKER:-0}" = "1" ] && command -v docker >/dev/null 2>&1; then
  echo "[Docker] docker compose up -d"
  docker compose up -d
  docker compose ps
  exit 0
fi
if [ -f logs/api.pid ] && kill -0 "$(cat logs/api.pid)" 2>/dev/null; then
  echo "服务已在运行，PID=$(cat logs/api.pid)"; exit 0
fi
eval "$(conda shell.bash hook)"
conda activate "$ENV_NAME"
echo "启动 API：http://$HOST:$PORT/docs"
nohup python -m uvicorn app:app --host "$HOST" --port "$PORT" > logs/api.log 2>&1 &
echo $! > logs/api.pid
sleep 3
curl -fsS "http://127.0.0.1:$PORT/health" && echo " 启动成功" || { echo "启动失败，查看 logs/api.log"; exit 1; }
