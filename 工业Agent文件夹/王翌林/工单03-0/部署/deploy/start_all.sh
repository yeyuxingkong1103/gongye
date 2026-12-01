#!/usr/bin/env bash
# 启动 API 与 Streamlit 验收台
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$(pwd)
mkdir -p logs data/store

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [[ -x .venv/bin/python ]]; then PY=.venv/bin/python; else PY=python; fi
export PYTHONPATH="$ROOT/研发/src"

if [[ ! -f data/index/vectors_anchor.npz ]]; then
  echo "未发现索引，先执行：python 研发/tools/make_assets.py && python 研发/scripts/build_all.py"
  exit 1
fi

if [[ -f logs/api.pid ]] && kill -0 "$(cat logs/api.pid)" 2>/dev/null; then
  echo "API 已在运行 pid=$(cat logs/api.pid)"
else
  nohup $PY -m uvicorn indus_agent.api.server:app --host 0.0.0.0 --port 8030 \
    > logs/api.log 2>&1 &
  echo $! > logs/api.pid
  echo "API 启动中：http://localhost:8030/docs (pid=$(cat logs/api.pid))"
fi

if [[ -f logs/ui.pid ]] && kill -0 "$(cat logs/ui.pid)" 2>/dev/null; then
  echo "UI 已在运行 pid=$(cat logs/ui.pid)"
else
  nohup $PY -m streamlit run 研发/web/streamlit_app.py --server.port 8530 \
    --server.address 0.0.0.0 --server.headless true > logs/ui.log 2>&1 &
  echo $! > logs/ui.pid
  echo "验收台启动中：http://localhost:8530 (pid=$(cat logs/ui.pid))"
fi

sleep 3
curl -s http://127.0.0.1:8030/api/v1/health || echo "API 尚未就绪，请查看 logs/api.log"
