#!/usr/bin/env bash
# ============================================================
# 工单8 一键安装（conda + CUDA + vLLM 可选）
# 用法：
#   bash install.sh                 # 安装基础依赖
#   FARMIND_CUDA=1 bash install.sh  # 安装 CUDA 版 torch
#   FARMIND_VLLM=1 bash install.sh  # 安装 vLLM（需 GPU）
# ============================================================
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
command -v conda >/dev/null || { echo "请先安装 conda"; exit 1; }
source "$(conda info --base)/etc/profile.d/conda.sh"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10 pip
conda activate "${ENV_NAME}"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单8_私有化部署与推理加速/部署/requirements.txt"

if [ "${FARMIND_CUDA:-0}" = "1" ]; then
  python -m pip install torch --index-url https://download.pytorch.org/whl/cu121
fi
if [ "${FARMIND_VLLM:-0}" = "1" ]; then
  python -m pip install vllm
fi

python - <<'PY'
import sys; sys.path.insert(0, ".")
from 工单8_私有化部署与推理加速.研发.src.model_router import ModelRouter
r = ModelRouter()
print("[install] 模型选型:", [x["model"] for x in r.rank_models("center")][:2])
print("[install] 72B FP8 显存估算(GB):", r.vram_gb(72, "FP8"))
PY
echo "[install] 完成。启动：bash start.sh"
