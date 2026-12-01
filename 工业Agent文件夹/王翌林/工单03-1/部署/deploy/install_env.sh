#!/usr/bin/env bash
# 工单03-1 环境安装：conda 环境 + CUDA 检测 + Python 依赖 + 中文 Embedding 模型检查
set -euo pipefail

ENV_NAME="${WO31_ENV_NAME:-wo031}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
MODEL_DIR="${WO31_MODEL_DIR:-$HOME/models/bge-large-zh-v1.5}"

echo "==> 1. 检查 conda"
if ! command -v conda >/dev/null 2>&1; then
  echo "未检测到 conda，请先安装 Miniconda/Anaconda" >&2
  exit 1
fi
eval "$(conda shell.bash hook)"

echo "==> 2. 创建/复用 conda 环境：${ENV_NAME}"
conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}" || conda create -y -n "${ENV_NAME}" python=3.10
conda activate "${ENV_NAME}"

echo "==> 3. CUDA 检测（无 GPU 时使用 CPU 推理）"
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
  conda install -y -c nvidia cudatoolkit=12.1 || echo "cudatoolkit 安装失败，继续使用 CPU"
else
  echo "未检测到 NVIDIA GPU，Embedding 使用 CPU 推理"
fi

echo "==> 4. 安装 Python 依赖"
python -m pip install --upgrade pip
python -m pip install -r "${ROOT}/部署/requirements.txt"

echo "==> 5. 检查中文 Embedding 模型"
if [ -f "${MODEL_DIR}/config.json" ]; then
  echo "已找到模型：${MODEL_DIR}"
else
  echo "未找到 ${MODEL_DIR}，将尝试从 HuggingFace 下载 BAAI/bge-large-zh-v1.5"
  export WO31_EMBED_MODEL="BAAI/bge-large-zh-v1.5"
fi

echo "==> 6. 自检"
python -c "import fastapi, pandas, networkx, fitz, transformers, torch; print('依赖自检通过')"
echo "安装完成。激活环境：conda activate ${ENV_NAME}"
