#!/usr/bin/env bash
# 工单02 MVP 环境安装脚本（Linux / WSL2）
# 用法：bash install.sh
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
CODE_DIR="$(cd "$ROOT/../研发/代码" && pwd)"
VENV="$ROOT/.venv"

echo "==> 1/4 检查 Python 版本"
python3 --version || { echo "未找到 python3，请先安装 3.10+"; exit 1; }

echo "==> 2/4 创建虚拟环境：$VENV"
python3 -m venv "$VENV"
# shellcheck disable=SC1091
source "$VENV/bin/activate"

echo "==> 3/4 安装依赖（使用清华镜像加速）"
pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
pip install -r "$CODE_DIR/requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple

echo "==> 4/4 构建向量索引"
cd "$CODE_DIR"
python scripts/build_index.py --rebuild

echo "安装完成。启动：bash $ROOT/start.sh"
