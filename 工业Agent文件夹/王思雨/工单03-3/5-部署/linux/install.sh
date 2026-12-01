#!/usr/bin/env bash
# 工单03-3 Linux 安装脚本：Conda + CUDA + 项目依赖
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")"; pwd)"
RT="$SCRIPT_DIR/../../../工单04/5-部署/runtime"
cd "$RT"

echo "[1/3] 检查 Python 环境 ..."
command -v python3 >/dev/null 2>&1 || { echo "请先安装 Python 3.11+"; exit 1; }

echo "[2/3] 安装依赖 ..."
if [ ! -x ".venv/bin/python" ]; then python3 -m venv .venv; fi
.venv/bin/python -m pip install -q -r requirements.txt

echo "[3/3] 生成配置 ..."
[ -f .env ] || cp .env.example .env
echo "安装完成：bash start.sh 启动，bash stop.sh 停止，bash healthcheck.sh 检查"
