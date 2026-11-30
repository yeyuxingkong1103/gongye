#!/usr/bin/env bash
# 工单3 安装脚本（综合集成需前序工单依赖）
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单3_智能化总体集成/部署/requirements.txt"
python - <<'PY'
import sys; sys.path.insert(0, ".")
from 工单3_智能化总体集成.研发.src.integration_pipeline import IntegrationPipeline
r = IntegrationPipeline().run()
print("[install] 15动作:", r["actions_passed"], "/15, 否决:", r["veto_all_pass"])
PY
echo "[install] 完成"
