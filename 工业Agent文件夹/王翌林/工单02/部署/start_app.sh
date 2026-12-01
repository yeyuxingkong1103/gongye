#!/usr/bin/env bash
# 启动 Streamlit 白盒调试工作台（默认 8501）
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV_DIR="${MVP_VENV:-$HOME/.venvs/w02}"
[[ -f "$VENV_DIR/bin/activate" ]] && source "$VENV_DIR/bin/activate"
mkdir -p logs
PORT="${MVP_APP_PORT:-8501}"
nohup streamlit run 研发/src/app_mvp_debugger.py --server.port "$PORT" --server.address 0.0.0.0 > logs/streamlit.log 2>&1 &
echo $! > logs/streamlit.pid
echo "Streamlit 已启动: http://localhost:$PORT  (PID $(cat logs/streamlit.pid))"
echo "日志: logs/streamlit.log"
