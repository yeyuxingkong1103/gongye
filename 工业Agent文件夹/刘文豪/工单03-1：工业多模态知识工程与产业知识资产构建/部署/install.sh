#!/usr/bin/env bash
# 工单4 安装脚本（conda + 知识工程依赖）
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单4_多模态知识工程/部署/requirements.txt"
python - <<'PY'
import sys; sys.path.insert(0, ".")
from 工单4_多模态知识工程.研发.src.knowledge_pipeline import KnowledgePipeline
s = KnowledgePipeline().run()
print("[install] 解析:", s["parse"]["parsed"], "加速比:", s["parse"]["speedup"],
      "图谱节点:", s["graph"]["nodes"])
PY
echo "[install] 完成"
