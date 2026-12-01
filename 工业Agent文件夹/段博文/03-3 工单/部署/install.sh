#!/usr/bin/env bash
# 03-3 工业设备故障智能诊断 Agent · 安装脚本（Linux / WSL）
# 用法：bash install.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$ROOT/研发/代码/backend"
ENV_NAME="industrial-diag-03-3"

echo "[1/5] 项目目录：$APP_DIR"

echo "[2/5] 准备 Python 环境（优先 conda，其次 venv）"
if command -v conda >/dev/null 2>&1; then
  # shellcheck disable=SC1091
  source "$(conda info --base)/etc/profile.d/conda.sh"
  if ! conda env list | grep -q "^${ENV_NAME} "; then
    conda create -y -n "$ENV_NAME" python=3.11
  fi
  conda activate "$ENV_NAME"
  echo "已激活 conda 环境：$ENV_NAME"
else
  if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv "$APP_DIR/.venv"
  fi
  # shellcheck disable=SC1091
  source "$APP_DIR/.venv/bin/activate"
  echo "已激活 venv：$APP_DIR/.venv"
fi

echo "[3/5] 检查 GPU / CUDA（本服务为 CPU 推理，CUDA 非必需）"
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
else
  echo "未检测到 nvidia-smi，使用 CPU 运行，功能不受影响"
fi

echo "[4/5] 安装依赖（清华镜像）"
python -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip install -r "$APP_DIR/requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple

echo "[5/5] 校验关键数据资产"
cd "$APP_DIR"
python - <<'PY'
from pathlib import Path
import sys
need = [
    "data/kb/50个故障案例库.md",
    "data/kb/电气安全红线十条.md",
    "data/graph/industrial_graph.json",
    "data/scada/points.json",
    "data/golden/golden_test_set.jsonl",
]
missing = [p for p in need if not Path(p).exists()]
if missing:
    print("缺少数据资产：", missing)
    sys.exit(1)
print("数据资产校验通过；知识库文档：", len(list(Path("data/kb").glob("*.md"))), "份")
PY

echo "安装完成。启动：bash start.sh    停止：bash stop.sh"
