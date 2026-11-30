#!/usr/bin/env bash
#
# 启动脚本：工单03-3 诊断Agent API 服务
# 功能：环境激活 + 健康检查 + 后台启动 + PID 文件 + 日志重定向
# 用法：bash start.sh [port]   （默认 8000）
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
DEV_DIR="$ROOT_DIR/02_研发"
PID_FILE="$SCRIPT_DIR/service.pid"
LOG_FILE="$SCRIPT_DIR/service.log"
PORT="${1:-8000}"
ENV_NAME="diag-agent"

# 幂等：先检查是否已在运行
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "服务已在运行 (PID=$(cat "$PID_FILE"))，端口 $PORT"
  exit 0
fi

# 激活 conda 环境（若存在）
if command -v conda >/dev/null 2>&1 && conda env list | grep -q "^${ENV_NAME} "; then
  eval "$(conda shell.bash hook)"
  conda activate "$ENV_NAME"
fi

cd "$DEV_DIR"
echo "启动诊断Agent API，端口 $PORT ..."
nohup python -m uvicorn diagnosis_api:app --host 127.0.0.1 --port "$PORT" \
  >"$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"
echo "服务已启动 PID=$PID，日志: $LOG_FILE"

# 健康检查（最多等待 10 秒）
echo -n "健康检查: "
for i in $(seq 1 10); do
  if curl -s "http://127.0.0.1:$PORT/health" 2>/dev/null | grep -q '"status":"ok"'; then
    echo "OK"
    echo "接口地址: http://127.0.0.1:$PORT"
    echo "诊断接口: POST http://127.0.0.1:$PORT/api/diagnosis"
    exit 0
  fi
  sleep 1
done
echo "WARN: 健康检查未通过，请查看日志 $LOG_FILE"
