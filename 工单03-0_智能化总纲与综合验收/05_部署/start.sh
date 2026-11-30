#!/usr/bin/env bash
# =============================================================================
# 工单03-0 启动脚本：环境激活 + 健康检查 + 后台启动 + PID文件 + 日志重定向
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$ROOT_DIR/logs"
PID_FILE="$LOG_DIR/mock_api.pid"
LOG_FILE="$LOG_DIR/mock_api.log"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-18080}"
HEALTH_URL="http://$HOST:$PORT/health"

mkdir -p "$LOG_DIR"

# --- 1. 环境激活（若存在 venv 则 source） ---
if [ -f "$ROOT_DIR/.venv/Scripts/activate" ]; then
  # shellcheck disable=SC1090
  source "$ROOT_DIR/.venv/Scripts/activate"
elif [ -f "$ROOT_DIR/.venv/bin/activate" ]; then
  # shellcheck disable=SC1090
  source "$ROOT_DIR/.venv/bin/activate"
fi

PYTHON_BIN="${PYTHON_BIN:-python}"

# --- 2. 幂等检查：已在运行则不重复启动 ---
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "服务已在运行，PID=$(cat "$PID_FILE")，跳过重复启动"
  exit 0
fi

# --- 3. 健康检查：端口已响应则视为外部服务占用 ---
if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
  echo "警告：$HEALTH_URL 已有服务响应，未启动本工单服务"
  exit 0
fi

# --- 4. 后台启动并写 PID ---
echo "启动 Mock API 服务：$HEALTH_URL"
nohup "$PYTHON_BIN" "$ROOT_DIR/02_研发/mock_api_server.py" >>"$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"

# --- 5. 启动后健康检查（最多 10 次，每次 1 秒） ---
for i in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
    echo "启动成功：PID=$(cat "$PID_FILE")，日志=$LOG_FILE"
    curl -fsS "$HEALTH_URL"
    echo
    exit 0
  fi
  sleep 1
done

echo "启动失败：10 秒内健康检查未通过，请查看 $LOG_FILE" >&2
tail -20 "$LOG_FILE" >&2 || true
exit 1
