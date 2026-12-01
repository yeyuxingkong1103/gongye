#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common.sh"
if [[ "${WO04_USE_CONDA:-0}" != 1 ]]; then
  command -v python3 >/dev/null
  [[ -x "$PYTHON" ]] || python3 -m venv "$(dirname "$(dirname "$PYTHON")")"
fi
[[ -f 部署/requirements.txt ]] || { echo '缺少后端部署/requirements.txt，安装终止' >&2; exit 1; }
if [[ "${WO04_OFFLINE:-0}" == 1 ]]; then
  [[ -f 部署/scripts/offline.py ]] || { echo '离线校验工具尚未交付，禁止跳过校验' >&2; exit 1; }
  "$PYTHON" 部署/scripts/offline.py verify "${WO04_OFFLINE_DIR:?请指定离线包目录}"
  "$PYTHON" -m pip install --no-index --find-links "$WO04_OFFLINE_DIR/wheels" -r 部署/requirements.txt
else
  "$PYTHON" -m pip install -r 部署/requirements.txt
fi
"$PYTHON" -m pip check
"$PYTHON" -c 'import uvicorn, wo04.api'
