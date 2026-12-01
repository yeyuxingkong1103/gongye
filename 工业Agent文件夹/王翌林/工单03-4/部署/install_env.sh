#!/usr/bin/env bash
# ============================================================
# 工单03-4 安装脚本：conda 环境（可选）+ CUDA 检测 + 依赖 + 自检
# 用法：bash 部署/install_env.sh
# 环境变量：WO034_ENV_NAME（默认 wo034）、CONDA_BIN
# ============================================================
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONDA_BIN="${CONDA_BIN:-$(command -v conda || true)}"
ENV_NAME="${WO034_ENV_NAME:-wo034}"

echo "==> [1/5] 系统与 CUDA 检测"
uname -a || true
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
  echo "检测到 NVIDIA GPU；本工程默认 CPU 可运行，向量库为 NumPy 哈希降级实现"
else
  echo "未检测到 GPU：全部功能（含评测/压测）在 CPU 上可运行"
fi

echo "==> [2/5] 创建/复用 conda 环境: $ENV_NAME"
if [ -n "$CONDA_BIN" ]; then
  eval "$("$CONDA_BIN" shell.bash hook)"
  if ! conda env list | awk '{print $1}' | grep -qx "$ENV_NAME"; then
    conda create -y -n "$ENV_NAME" python=3.10
  fi
  PY="$(conda run -n "$ENV_NAME" which python)"
else
  PY="$(command -v python3)"
  echo "未安装 conda，使用系统 Python: $PY"
fi
echo "Python: $($PY -V)"

echo "==> [3/5] 安装依赖"
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r 部署/requirements.txt

echo "==> [4/5] 初始化配置与目录"
if [ ! -f 部署/.env ]; then
  cp 部署/.env.example 部署/.env
  echo "已生成 部署/.env（默认全部走本地降级实现，可直接运行）"
fi
mkdir -p data/logs data/traces 优化/reports data/store data/knowledge data/snapshots \
         data/queues 设计/docs/images

echo "==> [5/5] 自检"
PYTHONPATH=研发/src "$PY" - <<'PY'
from wo034.common.config import CONFIG
from wo034.common.storage.layers import build_store
from wo034.mcp.registry import MCPRegistry

store = build_store()
print("base_dir     :", CONFIG.BASE_DIR)
print("storage_meta :", store.meta())
print("tools        :", [t["name"] for t in MCPRegistry(store=store).list_tools()])
PY

echo ""
echo "安装完成：bash 部署/start_all.sh 启动（默认 127.0.0.1:8034）"
