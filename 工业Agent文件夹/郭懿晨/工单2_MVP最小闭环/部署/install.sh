#!/usr/bin/env bash
# ============================================================
# 工单02 一键安装脚本（Linux / conda + 可选 CUDA）
# 用法：
#   bash install.sh                 # CPU 环境
#   FARMIND_CUDA=1 bash install.sh  # 安装 CUDA 版 PyTorch
# 环境变量：
#   FARMIND_ENV   环境名（默认 farmind）
#   FARMIND_CUDA  1 表示安装 CUDA 版 torch
# ============================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
PY_VER="3.10"
WITH_CUDA="${FARMIND_CUDA:-0}"

echo "[install] 项目根目录: $PROJECT_ROOT"
echo "[install] conda 环境:  $ENV_NAME (python $PY_VER)"

# ---- 定位 conda ----
if ! command -v conda >/dev/null 2>&1; then
  echo "[install] 未找到 conda，请先安装 Miniconda/Anaconda" >&2
  exit 1
fi
CONDA_BASE="$(conda info --base)"
# shellcheck disable=SC1091
source "${CONDA_BASE}/etc/profile.d/conda.sh"

# ---- 创建/复用环境 ----
if conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}"; then
  echo "[install] 环境已存在，复用并更新依赖"
else
  echo "[install] 创建 conda 环境并安装 CUDA toolkit(可选)"
  conda create -y -n "${ENV_NAME}" python="${PY_VER}" pip
fi
conda activate "${ENV_NAME}"

# ---- 安装 Python 依赖 ----
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_ROOT}/工单2_MVP最小闭环/部署/requirements.txt"

# ---- 可选：CUDA 版 PyTorch（本地 Embedding 推理加速） ----
if [ "${WITH_CUDA}" = "1" ]; then
  echo "[install] 安装 CUDA 版 PyTorch (cu121)"
  python -m pip install torch --index-url https://download.pytorch.org/whl/cu121
  python - <<'PY'
import torch
print("[install] CUDA available:", torch.cuda.is_available(),
      "devices:", torch.cuda.device_count())
PY
fi

# ---- 校验 ----
python - <<'PY'
import sys, importlib
sys.path.insert(0, ".")
mods = ["fastapi", "uvicorn", "streamlit", "sentence_transformers",
        "rank_bm25", "jieba", "matplotlib"]
missing = [m for m in mods if importlib.util.find_spec(m) is None]
print("[install] 缺失依赖:", missing or "无")
from farmind.config import get_settings
print("[install] farmind 配置加载成功，KB:", get_settings().kb_dir)
PY

echo "[install] 完成。后续: bash start.sh"
