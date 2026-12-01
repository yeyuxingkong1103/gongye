#!/usr/bin/env bash
# ============================================================
# 工单03-3 安装脚本：conda 环境 + CUDA 检测 + Python 依赖 + 自检
# 用法：bash 部署/install_env.sh
# 可用环境变量：WO033_ENV_NAME（默认 wo033）、CONDA_BIN、WO033_MODELS_DIR
# ============================================================
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONDA_BIN="${CONDA_BIN:-$(command -v conda || true)}"
ENV_NAME="${WO033_ENV_NAME:-wo033}"

echo "==> [1/5] 检测操作系统与 CUDA/GPU"
uname -a || true
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
  echo "检测到 NVIDIA GPU，可按需启用 CUDA 版 PyTorch（部署/environment.yml 中取消注释）"
else
  echo "未检测到 NVIDIA GPU：使用 CPU 推理；MockLLM + 本地检索仍可完整运行"
fi

echo "==> [2/5] 创建/复用 conda 环境: $ENV_NAME"
if [ -n "$CONDA_BIN" ]; then
  # shellcheck disable=SC1091
  eval "$("$CONDA_BIN" shell.bash hook)"
  if ! conda env list | awk '{print $1}' | grep -qx "$ENV_NAME"; then
    conda create -y -n "$ENV_NAME" python=3.10
  fi
  PY="$(conda run -n "$ENV_NAME" which python)"
else
  PY="$(command -v python3)"
  echo "未安装 conda，直接使用系统 Python: $PY"
fi
echo "Python: $($PY -V)"

echo "==> [3/5] 安装 Python 依赖"
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r 部署/requirements.txt

echo "==> [4/5] 初始化配置与目录"
if [ ! -f 部署/.env ]; then
  cp 部署/.env.example 部署/.env
  echo "已生成 部署/.env（默认 MockLLM + MOCK SCADA，可直接运行）"
fi
mkdir -p data/logs data/traces 优化/reports data/scada data/memory data/store 设计/docs/images 测试/docs/images 优化/reports

echo "==> [5/5] 自检"
PYTHONPATH=研发/src "$PY" - <<'PY'
from wo033.common.config import CONFIG, load_agent_config, prompt_info, schema_info
from wo033.common.stores import storage_meta
print("base_dir      :", CONFIG.BASE_DIR)
print("agent_config  :", load_agent_config("single")["config_version"])
print("prompt        :", prompt_info("v1")["version"], prompt_info("v1")["sha1"][:12])
print("schema        :", schema_info()["sha1"][:12])
print("storage_meta  :", storage_meta())
PY

echo ""
echo "安装完成。"
echo "  启动：bash 部署/start_all.sh"
echo "  健康检查：curl http://127.0.0.1:8033/health"
echo "  停止：bash 部署/stop_all.sh"
