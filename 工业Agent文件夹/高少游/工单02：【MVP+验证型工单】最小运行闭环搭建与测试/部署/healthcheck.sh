#!/usr/bin/env bash
# IFD-Agent Linux 健康检查
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$(dirname "$ROOT")"; fi
if [ ! -f "$ROOT/requirements.txt" ]; then ROOT="$ROOT/研发"; fi
cd "$ROOT"
PORT="${PORT:-8000}"
python scripts/healthcheck.py
if command -v curl >/dev/null 2>&1; then
  curl -fsS "http://127.0.0.1:$PORT/health" && echo " API OK" || echo "[WARN] API 未启动（本地验收可忽略）"
fi
