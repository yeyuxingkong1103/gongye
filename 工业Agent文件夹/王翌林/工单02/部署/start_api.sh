#!/usr/bin/env bash
# 启动 FastAPI 接口服务（默认 8010）
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV_DIR="${MVP_VENV:-$HOME/.venvs/w02}"
[[ -f "$VENV_DIR/bin/activate" ]] && source "$VENV_DIR/bin/activate"
mkdir -p logs
PORT="${MVP_API_PORT:-8010}"
nohup uvicorn mvp_rag.api:app --app-dir 研发/src --host 0.0.0.0 --port "$PORT" > logs/api.log 2>&1 &
echo $! > logs/api.pid
echo "API 已启动: http://localhost:$PORT/docs  (PID $(cat logs/api.pid))"
echo "日志: logs/api.log"
