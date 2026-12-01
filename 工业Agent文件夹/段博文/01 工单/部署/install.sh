#!/usr/bin/env bash
# 依赖安装：创建独立 venv 并安装研发/代码/requirements.txt
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CODE_DIR="$(dirname "$BASE_DIR")/研发/代码"
VENV_DIR="$BASE_DIR/.venv"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "[1/3] 检查 Python 版本（要求 3.12+）"
"$PYTHON_BIN" - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit("Python 版本过低：%s，请升级到 3.12" % sys.version.split()[0])
print("当前 Python：", sys.version.split()[0])
PY

echo "[2/3] 创建虚拟环境：$VENV_DIR"
if [ ! -d "$VENV_DIR" ]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
else
  echo "虚拟环境已存在，跳过创建"
fi

echo "[3/3] 安装依赖"
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -r "$CODE_DIR/requirements.txt"

echo "安装完成。启动服务：bash \"$BASE_DIR/start.sh\""
