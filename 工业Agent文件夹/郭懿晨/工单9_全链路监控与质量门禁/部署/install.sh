#!/usr/bin/env bash
# 工单9 安装脚本
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单9_全链路监控与质量门禁/部署/requirements.txt"
python - <<'PY'
import sys; sys.path.insert(0, ".")
from 工单9_全链路监控与质量门禁.研发.src.quality_gate import QualityGate
g = QualityGate()
print("[install] 门禁阈值:", g.thresholds)
PY
echo "[install] 完成"
