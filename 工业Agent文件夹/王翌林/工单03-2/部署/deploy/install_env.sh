#!/usr/bin/env bash
# 环境安装：conda 环境 + CUDA 检测 + 依赖安装（离线可复用 03-1 模型）
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

CONDA_BIN="${CONDA_BIN:-$(command -v conda || true)}"
ENV_NAME="${WO32_ENV_NAME:-wo032}"

echo "==> 检测 CUDA / GPU"
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true
else
  echo "未检测到 NVIDIA GPU，使用 CPU 推理（bge-large + reranker 仍可运行）"
fi

echo "==> 创建/复用 conda 环境: $ENV_NAME"
if [ -n "$CONDA_BIN" ]; then
  if ! "$CONDA_BIN" env list | grep -q "^$ENV_NAME "; then
    "$CONDA_BIN" create -y -n "$ENV_NAME" python=3.10
  fi
  PY="$("$CONDA_BIN" run -n "$ENV_NAME" which python)"
else
  PY="$(command -v python3)"
  echo "未安装 conda，直接使用 $PY"
fi

echo "==> 安装 Python 依赖"
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r 部署/requirements.txt

echo "==> 下载/校验本地模型（如已存在则跳过）"
MODELS_DIR="${WO32_MODELS_DIR:-/home/dabaie/models}"
for model in bge-large-zh-v1.5 bge-reranker-v2-m3; do
  if [ -d "$MODELS_DIR/$model" ]; then
    echo "  已存在: $MODELS_DIR/$model"
  else
    echo "  缺失: $MODELS_DIR/$model，请从离线包拷贝或设置 WO32_EMBED_MODEL/WO32_RERANKER_MODEL"
  fi
done

echo "==> 自检"
PYTHONPATH=研发/src "$PY" -c "from wo032.common.config import load_retrieval_config; print('config ok:', load_retrieval_config('hybrid')['config_version'])"
echo "安装完成。启动服务：bash 部署/deploy/start_all.sh"
