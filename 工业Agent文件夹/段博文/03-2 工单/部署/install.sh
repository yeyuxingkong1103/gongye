#!/usr/bin/env bash
# 03-2 工业混合检索与知识图谱增强引擎 · 安装脚本
# 用法：bash install.sh [--skip-eval]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$ROOT/研发/代码"
ENV_NAME="industrial-rag"
SKIP_EVAL="${1:-}"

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

echo "[3/5] 安装依赖（清华镜像）"
python -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip install -r "$APP_DIR/requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple

echo "[4/5] 校验 03-1 知识快照"
cd "$APP_DIR"
python - <<'PY'
from pathlib import Path
import sys
base = Path.cwd() / "data" / "kb"
need = ["parents.json", "children.jsonl", "golden_set.json", "graph.json"]
missing = [name for name in need if not (base / name).exists()]
if missing:
    print("缺少知识快照文件：", missing)
    sys.exit(1)
print("知识快照校验通过：", ", ".join(need))
PY

if [ "$SKIP_EVAL" != "--skip-eval" ]; then
  echo "[5/5] 执行离线评测（约 30 秒），产物写入 data/output"
  python run_eval.py
else
  echo "[5/5] 跳过离线评测"
fi

echo "安装完成。启动：bash start.sh    停止：bash stop.sh"
