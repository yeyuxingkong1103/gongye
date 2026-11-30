#!/usr/bin/env bash
# =============================================================================
# 工单03-2 启动脚本：环境激活 + 健康检查 + 后台启动 + PID + 日志重定向
# 用法：bash 05_部署/start.sh
# =============================================================================
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$BASE/05_部署/api_server.pid"
LOG_FILE="$BASE/05_部署/api_server.log"
PORT="${API_PORT:-8000}"

# --- 选择 Python 解释器（优先虚拟环境） ---
if [[ -x "$BASE/.venv/Scripts/python.exe" ]]; then
    PY="$BASE/.venv/Scripts/python.exe"
elif [[ -x "$BASE/.venv/bin/python" ]]; then
    PY="$BASE/.venv/bin/python"
else
    PY="$(command -v python3 || command -v python)"
fi

echo "[启动] Python = $PY"

# --- 健康检查：模块可导入即视为环境正常 ---
if ! "$PY" -c "import sys; sys.path.insert(0, '$BASE/02_研发'); import enhanced_rag_service, PIL" 2>/dev/null; then
    echo "[ERROR] 健康检查失败：依赖缺失，请先运行 install.sh" >&2
    exit 1
fi
echo "[启动] 健康检查通过"

# --- 幂等：已在运行则不重复启动 ---
if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "[启动] 服务已在运行，PID=$(cat "$PID_FILE")"
    exit 0
fi

# --- 后台启动 + PID + 日志重定向 ---
nohup "$PY" "$BASE/02_研发/api_server.py" --port "$PORT" \
    >"$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" >"$PID_FILE"
sleep 1

if kill -0 "$PID" 2>/dev/null; then
    echo "[启动] 统一检索 API 已启动：http://127.0.0.1:$PORT"
    echo "[启动] PID=$PID  日志=$LOG_FILE"
else
    echo "[ERROR] 启动失败，请查看日志：$LOG_FILE" >&2
    exit 1
fi
