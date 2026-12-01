#!/usr/bin/env bash
# =============================================================
# 工单04 部署 · 环境安装脚本（Linux）
# 作用：安装 Miniconda、创建 conda 环境、安装 CUDA/PyTorch、项目依赖与镜像
# 用法：bash install.sh
# =============================================================
set -euo pipefail

CONDA_HOME="${CONDA_HOME:-$HOME/miniconda3}"
ENV_NAME="${ENV_NAME:-industrial-diag}"
PY_VER="3.11"
CUDA_VER="${CUDA_VER:-121}"   # 121 表示 CUDA 12.1，可按显卡驱动调整

echo "[1/6] 检查 Miniconda ..."
if [ ! -x "$CONDA_HOME/bin/conda" ]; then
  echo "未检测到 conda，开始安装 Miniconda 到 $CONDA_HOME"
  curl -fsSL https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh -o /tmp/miniconda.sh
  bash /tmp/miniconda.sh -b -p "$CONDA_HOME"
fi
source "$CONDA_HOME/etc/profile.d/conda.sh"

echo "[2/6] 创建 conda 环境 $ENV_NAME (Python $PY_VER) ..."
if ! conda env list | grep -q "^$ENV_NAME "; then
  conda create -y -n "$ENV_NAME" "python=$PY_VER"
fi
conda activate "$ENV_NAME"

echo "[3/6] 安装 CUDA/PyTorch ..."
pip install --no-cache-dir torch torchvision --index-url "https://download.pytorch.org/whl/cu${CUDA_VER}" || \
  echo "[警告] PyTorch 安装失败，可改用 CPU 版本继续"

echo "[4/6] 安装项目依赖 ..."
pip install --no-cache-dir -r requirements.txt

echo "[5/6] 准备配置文件 ..."
[ -f .env ] || cp .env.example .env
echo "请编辑 .env 填写 DEEPSEEK_API_KEY；不填则使用 MOCK_LLM=true 离线运行"

echo "[6/6] 校验环境 ..."
python -c "import fastapi, httpx, uvicorn; print('依赖 OK')"
nvidia-smi || echo "[提示] 未检测到 NVIDIA GPU，可用 CPU 运行（性能较低）"

echo "安装完成。启动：bash start.sh；停止：bash stop.sh；健康检查：bash healthcheck.sh"
