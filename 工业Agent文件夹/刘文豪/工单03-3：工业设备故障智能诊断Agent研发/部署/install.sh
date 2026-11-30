#!/usr/bin/env bash
# 工单6 安装脚本
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单6_故障诊断Agent/部署/requirements.txt"
python - <<'PY'
import sys; sys.path.insert(0, ".")
from 工单6_故障诊断Agent.研发.src.diagnosis_agent import DiagnosisAgent
a = DiagnosisAgent()
d = a.run("主起升变频器报ERR04")
print("[install] 诊断就绪, 置信度:", d.confidence_score, "安全:", d.safety_passed)
PY
echo "[install] 完成"
