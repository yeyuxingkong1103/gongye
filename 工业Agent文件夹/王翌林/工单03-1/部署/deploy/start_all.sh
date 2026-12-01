#!/usr/bin/env bash
# 一键启动：产物缺失则先建库，再启动 API
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "${ROOT}"
export PYTHONPATH="${ROOT}/研发/src:${PYTHONPATH:-}"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || command -v python)}"
if [ ! -f "data/index/vectors_anchor.npz" ] || [ ! -f "data/graph/graph.cypher" ]; then
  echo "==> 未检测到完整产物，执行全量构建"
  "${PYTHON_BIN}" 研发/scripts/build_all.py
fi
bash 部署/deploy/start_api.sh
