#!/usr/bin/env bash
# =============================================================================
# 工单02 · 启动脚本 start.sh
# 用途：环境激活 + 健康检查 + 后台启动 + PID 文件 + 日志重定向
# =============================================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_NAME="${ENV_NAME:-gongdan02}"
PID_FILE="${BASE_DIR}/05_部署/app.pid"
LOG_FILE="${BASE_DIR}/05_部署/app.log"
PORT="${PORT:-8501}"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

# ---------- 1. 环境激活 ----------
if command -v conda >/dev/null 2>&1 && conda env list | grep -q "^${ENV_NAME}[[:space:]]"; then
    # shellcheck disable=SC1091
    eval "$(conda shell.bash hook)"
    conda activate "${ENV_NAME}"
    log "已激活 conda 环境: ${ENV_NAME}"
else
    log "使用当前 Python 环境。"
fi

# ---------- 2. 健康检查：核心模块可导入 + 数据文件齐全 ----------
log "执行健康检查 ..."
python - <<'PY' || { log "健康检查失败，终止启动。"; exit 1; }
import os, sys
base = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(base, "02_研发"))
from mock_vector_db import MockVectorDB  # noqa: E402
rows = MockVectorDB().search("ERR04怎么修？", top_k=3)
assert len(rows) == 3, "检索链路异常"
for name in ("golden_test_set.jsonl", "badcases_pool.jsonl"):
    assert os.path.exists(os.path.join(base, "02_研发", name)), f"缺少数据文件: {name}"
print("健康检查通过：检索链路 OK，数据文件齐全")
PY

# ---------- 3. 防止重复启动 ----------
if [ -f "${PID_FILE}" ] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
    log "服务已在运行 (PID=$(cat "${PID_FILE}"))，跳过重复启动。"
    exit 0
fi

# ---------- 4. 后台启动 + PID + 日志重定向 ----------
log "启动 Streamlit 白盒调试台，端口 ${PORT} ..."
cd "${BASE_DIR}/02_研发"
nohup streamlit run app_mvp_debugger.py \
    --server.port "${PORT}" --server.address 0.0.0.0 \
    > "${LOG_FILE}" 2>&1 &
echo $! > "${PID_FILE}"
log "启动完成: PID=$(cat "${PID_FILE}")，日志=${LOG_FILE}"
log "访问地址: http://localhost:${PORT}"
