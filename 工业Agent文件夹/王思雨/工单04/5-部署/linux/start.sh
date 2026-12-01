#!/usr/bin/env bash
# 工单04 Linux 启动脚本
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")"; pwd)"
RT="$SCRIPT_DIR/../runtime"
cd "$RT"
export PYTHONPATH="$RT/src"
export MOCK_LLM="${MOCK_LLM:-true}"
PORT="${PORT:-8010}"

if [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; else PY="python3"; fi
nohup "$PY" -m uvicorn apps.api.main:app --host 0.0.0.0 --port "$PORT" > "工单04.log" 2>&1 &
echo "已启动 工单04：http://127.0.0.1:$PORT/app/"
