#!/usr/bin/env bash
# 工单7 安装脚本
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单7_智能工单与ERP_EAM闭环/部署/requirements.txt"
python - <<'PY'
import sys; sys.path.insert(0, ".")
from 工单7_智能工单与ERP_EAM闭环.研发.src.workorder_service import WorkOrderService
print("[install] 工单服务就绪, ERP 备件数:", len(WorkOrderService().erp.db))
PY
echo "[install] 完成"
