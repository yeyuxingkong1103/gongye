#!/usr/bin/env bash
# IFD-Agent Linux 安装脚本：conda 环境 + CUDA 检测 + 依赖安装
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$(dirname "$ROOT")"; fi
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$ROOT/研发"; fi
cd "$ROOT"
ENV_NAME="${ENV_NAME:-ifd-agent}"
echo "== IFD-Agent Linux 安装 =="
if ! command -v conda >/dev/null 2>&1; then
  echo "[ERROR] 未找到 conda，请先安装 Miniconda/Anaconda 并初始化 shell"; exit 1
fi
if ! conda env list | awk '{print $1}' | grep -qx "$ENV_NAME"; then
  echo "[1/5] 创建 conda 环境 $ENV_NAME (python=3.11)"
  conda create -y -n "$ENV_NAME" python=3.11
else
  echo "[1/5] 复用 conda 环境 $ENV_NAME"
fi
eval "$(conda shell.bash hook)"
conda activate "$ENV_NAME"
echo "[2/5] 安装 Python 依赖"
python -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m playwright install chromium || true
echo "[3/5] 检测 CUDA"
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader | head -n 1
  command -v nvcc >/dev/null 2>&1 && nvcc --version | tail -n 1 || echo "[WARN] 未找到 nvcc，仅使用驱动运行"
  if [ "${INSTALL_VLLM:-1}" = "1" ]; then
    echo "[4/5] 安装 vLLM（GPU 推理）"
    python -m pip install vllm==0.6.3 || echo "[WARN] vLLM 安装失败，可 CPU 降级运行"
  fi
else
  echo "[WARN] 未检测到 NVIDIA GPU/CUDA，按 CPU 模式运行"
fi
echo "[5/5] 初始化配置"
[ -f .env ] || cp .env.example .env
chmod +x deploy/*.sh 2>/dev/null || true
python scripts/healthcheck.py
echo "== 安装完成：bash deploy/start.sh 启动 =="
