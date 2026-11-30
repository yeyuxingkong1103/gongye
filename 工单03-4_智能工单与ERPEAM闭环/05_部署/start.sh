#!/usr/bin/env bash
# ============================================================
# 工单03-4 启动脚本
# 功能：环境激活 + 端口占用检查 + 后台启动 + PID 文件 + 日志重定向 + 健康检查
# 用法：bash 05_部署/start.sh [--port 8080]
# 作者：工业设备故障智能诊断与工单管理Agent 项目组
# 日期：2026-11-27
# ============================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_DIR="$BASE_DIR/.venv"
PID_FILE="$BASE_DIR/.mock_api.pid"
LOG_FILE="$BASE_DIR/mock_api.log"
PORT="${2:-8080}"
if [[ "${1:-}" == "--port" ]]; then PORT="${2:-8080}"; fi
HEALTH_URL="http://127.0.0.1:${PORT}/health"

echo "[启动] 工单03-4 Mock API Server 端口=$PORT"

# --- 1. 幂等：已在运行则直接返回 ---
if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE")"
  if kill -0 "$OLD_PID" 2>/dev/null; then
    echo "[启动] 服务已在运行 PID=$OLD_PID，跳过重复启动"
    exit 0
  fi
  rm -f "$PID_FILE"
fi

# --- 2. 激活虚拟环境 ---
if [[ -f "$ENV_DIR/Scripts/activate" ]]; then
  # shellcheck disable=SC1091
  source "$ENV_DIR/Scripts/activate"
elif [[ -f "$ENV_DIR/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source "$ENV_DIR/bin/activate"
else
  echo "[启动] 未找到虚拟环境，请先执行 install.sh"
  exit 1
fi

# --- 3. 后台启动（日志重定向） ---
cd "$BASE_DIR"
python 02_研发/mock_api_server.py --port "$PORT" >> "$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"
echo "[启动] 进程已启动 PID=$PID 日志=$LOG_FILE"

# --- 4. 健康检查（最多等待 10 秒） ---
for i in $(seq 1 20); do
  if python -c "import urllib.request;urllib.request.urlopen('$HEALTH_URL',timeout=1)" >/dev/null 2>&1; then
    echo "[启动] 健康检查通过: $HEALTH_URL"
    exit 0
  fi
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "[启动] 进程意外退出，请查看日志: $LOG_FILE"
    tail -20 "$LOG_FILE"
    rm -f "$PID_FILE"
    exit 1
  fi
  sleep 0.5
done

echo "[启动] 健康检查超时，请查看日志: $LOG_FILE"
tail -20 "$LOG_FILE"
exit 1
