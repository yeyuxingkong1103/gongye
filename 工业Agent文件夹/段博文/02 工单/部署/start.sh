#!/usr/bin/env bash
# 工单02 MVP 启动脚本（Linux / WSL2）
# 用法：bash start.sh   （默认端口 18501）
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
CODE_DIR="$(cd "$ROOT/../研发/代码" && pwd)"
VENV="$ROOT/.venv"
PORT="${PORT:-18501}"
LOG_DIR="$ROOT/logs"
PID_FILE="$LOG_DIR/mvp_debugger.pid"

mkdir -p "$LOG_DIR"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "服务已在运行，PID=$(cat "$PID_FILE")，端口 $PORT"
  exit 0
fi

# 激活虚拟环境（不存在则提示先执行 install.sh）
if [ -f "$VENV/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
else
  echo "[警告] 未找到虚拟环境，使用系统 python。建议先执行 bash install.sh"
fi

export MVP_EMBED_BACKEND="${MVP_EMBED_BACKEND:-lsa}"
export MVP_LLM_MODE="${MVP_LLM_MODE:-offline}"

cd "$CODE_DIR"
echo "==> 构建/校验索引"
python scripts/build_index.py

echo "==> 启动 Streamlit 白盒工作台，端口 $PORT"
nohup python -m streamlit run app_mvp_debugger.py \
  --server.port "$PORT" --server.address 0.0.0.0 --server.headless true \
  > "$LOG_DIR/streamlit.log" 2>&1 &

echo $! > "$PID_FILE"
sleep 3

if curl -sf "http://127.0.0.1:$PORT/_stcore/health" > /dev/null; then
  echo "启动成功：http://127.0.0.1:$PORT  日志：$LOG_DIR/streamlit.log"
else
  echo "启动失败，请查看 $LOG_DIR/streamlit.log"
  exit 1
fi
