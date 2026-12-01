#!/usr/bin/env bash
# 本地模式默认使用项目venv；显式WO04_USE_CONDA=1时使用conda。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
umask 077
mkdir -p var
chmod 700 var
if [[ -f 部署/.env ]]; then set -a; source 部署/.env; set +a; fi
export WO04_ENV="${WO04_ENV:-demo}" WO04_MODE="${WO04_MODE:-mock}"
export WO04_DATABASE_URL="${WO04_DATABASE_URL:-sqlite:///$ROOT/var/wo04.db}"
export PYTHONPATH="$ROOT/研发/src${PYTHONPATH:+:$PYTHONPATH}"
PYTHON="${WO04_PYTHON:-/home/dabaie/.venvs/w02/bin/python}"
if [[ "${WO04_USE_CONDA:-0}" == 1 ]]; then
  command -v conda >/dev/null || { echo '缺少conda' >&2; exit 1; }
  PYTHON="${CONDA_PREFIX:?先conda activate wo04}/bin/python"
fi
