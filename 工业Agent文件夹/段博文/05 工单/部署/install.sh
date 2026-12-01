#!/usr/bin/env bash
# 工单05 质量平台 Linux 安装脚本（幂等）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QUALITY_DIR="$(cd "$ROOT/../研发/代码/quality" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "[1/5] 检查 Python"
"${PYTHON_BIN}" --version

echo "[2/5] 创建虚拟环境"
if [ ! -d "${QUALITY_DIR}/.venv" ]; then
  "${PYTHON_BIN}" -m venv "${QUALITY_DIR}/.venv"
fi
# shellcheck disable=SC1091
source "${QUALITY_DIR}/.venv/bin/activate"

echo "[3/5] 安装依赖"
pip install --upgrade pip
pip install -r "${QUALITY_DIR}/requirements.txt"

echo "[4/5] 初始化目录与环境变量"
mkdir -p "${QUALITY_DIR}/data/traces" "${QUALITY_DIR}/data/reports" \
         "${QUALITY_DIR}/data/badcases" "${QUALITY_DIR}/data/golden" "${ROOT}/logs"
if [ ! -f "${ROOT}/.env" ]; then
  cp "${ROOT}/.env.example" "${ROOT}/.env"
fi

echo "[5/5] 部署自检"
cd "${QUALITY_DIR}"
python -c "import fastapi, uvicorn, pytest, jieba, matplotlib; print('依赖自检通过')"
echo "安装完成。启动：bash ${ROOT}/start.sh"
