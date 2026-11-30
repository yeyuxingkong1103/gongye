#!/usr/bin/env bash
# 工单01 安装脚本：创建 conda 环境并安装轻量依赖（pydantic 等）
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install pydantic>=2.5 pyyaml>=6.0
python - <<'PY'
import sys; sys.path.insert(0, ".")
from 研发.src.schema_contracts import load_example
print("[install] 六要素契约校验:", load_example().missing_elements() or "齐全")
PY
echo "[install] 完成"
