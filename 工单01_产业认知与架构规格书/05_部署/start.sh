#!/usr/bin/env bash
# =============================================================================
# 工单01 启动脚本：环境激活 + 健康检查 + 后台启动 Mock 接口 + PID 文件 + 日志
# Mock 接口仅用于 JMeter 压测脚本连通性演示；真实 Scada-LTS/ERP/EAM 地址为
# UNKNOWN（现场探查确认），不在本脚本中编造。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_NAME="gongdan01"
PID_FILE="${SCRIPT_DIR}/gongdan01.pid"
LOG_FILE="${SCRIPT_DIR}/gongdan01_service.log"
PORT="8080"

# --- 1. 环境激活（若 conda 环境存在）---
if command -v conda >/dev/null 2>&1 && conda env list | grep -Eq "^${ENV_NAME}[[:space:]]"; then
    # shellcheck disable=SC1091
    eval "$(conda shell.bash hook)"
    conda activate "${ENV_NAME}"
    echo "已激活 conda 环境: ${ENV_NAME}"
else
    echo "conda 环境不存在（UNKNOWN/未安装），使用系统 Python"
fi

# --- 2. 幂等检查：服务已在运行则不重复启动 ---
if [[ -f "${PID_FILE}" ]] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
    echo "服务已在运行，PID=$(cat "${PID_FILE}")，跳过启动（幂等）"
    exit 0
fi

# --- 3. 健康检查：依赖模块可导入 ---
# Git Bash 下 pwd 给出 /c/... 形式，Windows Python 不识别；用 cygpath 转换为原生路径
if command -v cygpath >/dev/null 2>&1; then
    DEV_DIR="$(cygpath -w "${PROJECT_DIR}/02_研发")"
else
    DEV_DIR="${PROJECT_DIR}/02_研发"
fi
python -c "import sys; sys.path.insert(0, r'${DEV_DIR}'); import roi_calculator, data_inventory, slang_dictionary, contract_generator; print('模块导入自检 OK')"

# --- 4. 后台启动本地 Mock API（标准库 http.server，无额外依赖）---
python - > "${LOG_FILE}" 2>&1 <<'PY' &
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json


class MockHandler(BaseHTTPRequestHandler):
    """Scada-LTS 测点接口的本地演示 Mock，响应值非真实现场读数。"""

    def do_GET(self) -> None:
        payload = {
            "xid": "DP_INVERTER_01_DC_VOLT",
            "value": 712.5,
            "unit": "V",
            "quality_flag": "GOOD",
            "note": "演示 Mock，非现场真实读数",
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        pass  # 静默访问日志，避免刷屏；错误仍由底层输出


ThreadingHTTPServer(("127.0.0.1", 8080), MockHandler).serve_forever()
PY
echo $! > "${PID_FILE}"
echo "Mock API 已后台启动，PID=$(cat "${PID_FILE}")，日志=${LOG_FILE}"

# --- 5. 启动后健康检查（最多等待 10 次，每次 0.5 秒）---
for i in $(seq 1 10); do
    if python -c "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:${PORT}/api/point_value/getValue/DP_INVERTER_01_DC_VOLT', timeout=1); assert b'xid' in r.read(); print('HTTP 健康检查 OK')" 2>/dev/null; then
        echo "服务启动成功"
        exit 0
    fi
    sleep 0.5
done
echo "健康检查失败，请查看日志: ${LOG_FILE}" >&2
exit 1
