#!/usr/bin/env bash
# 安装环境：优先 venv，支持 conda；自动选择 CPU / CUDA 版 PyTorch
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$(pwd)

USE_CONDA=${USE_CONDA:-0}
PY_VER=${PY_VER:-3.10}
PIP_INDEX=${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}

echo "== 工单03-0 环境安装 =="

if [[ "$USE_CONDA" == "1" ]] && command -v conda >/dev/null 2>&1; then
  echo "[1/4] 使用 conda 创建环境 indus03"
  conda create -y -n indus03 python=${PY_VER} || true
  # shellcheck disable=SC1091
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate indus03
  PY=python
else
  echo "[1/4] 使用 venv 创建 .venv"
  python3 -m venv .venv
  # shellcheck disable=SC1091
  source .venv/bin/activate
  PY=python
fi

echo "[2/4] 安装 PyTorch（自动检测 CUDA）"
if command -v nvidia-smi >/dev/null 2>&1; then
  echo "检测到 NVIDIA GPU，安装 cu121 版本"
  $PY -m pip install --index-url https://download.pytorch.org/whl/cu121 torch torchvision
else
  echo "未检测到 GPU，安装 CPU 版本"
  $PY -m pip install torch --index-url https://download.pytorch.org/whl/cpu
fi

echo "[3/4] 安装其余依赖"
$PY -m pip install -i "$PIP_INDEX" -r 部署/requirements.txt

echo "[4/4] 检查 bge 模型"
MODEL_PATH=${WO3_EMBED_MODEL:-$HOME/models/bge-large-zh-v1.5}
if [[ -d "$MODEL_PATH" ]]; then
  echo "已找到本地模型：$MODEL_PATH"
else
  echo "警告：未找到 $MODEL_PATH"
  echo "请从 ModelScope 下载 BAAI/bge-large-zh-v1.5 到该目录，或设置 WO3_EMBED_MODEL 指向本地路径。"
fi

cat > .env <<EOF
WO3_EMBED_MODEL=$MODEL_PATH
WO3_EMBED_BACKEND=bge
WO3_SCADA_MODE=auto
WO3_SCADA_BASE_URL=http://127.0.0.1:8080/Scada-LTS
WO3_SCADA_USER=admin
WO3_SCADA_PASSWORD=admin
EOF

mkdir -p data/store data/index logs
echo "完成。请执行：source .venv/bin/activate && bash 部署/deploy/start_all.sh"
