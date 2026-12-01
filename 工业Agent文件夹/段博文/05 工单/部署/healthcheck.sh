#!/usr/bin/env bash
# 健康检查：返回 0 表示健康
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set -a
[ -f "${ROOT}/.env" ] && source "${ROOT}/.env"
set +a
HOST="${QUALITY_HEALTH_HOST:-127.0.0.1}"
PORT="${QUALITY_PORT:-8038}"
URL="http://${HOST}:${PORT}/api/health"

if command -v curl >/dev/null 2>&1; then
  RESP="$(curl -fsS --max-time 5 "${URL}")"
elif command -v wget >/dev/null 2>&1; then
  RESP="$(wget -qO- --timeout=5 "${URL}")"
else
  echo "未找到 curl/wget"
  exit 2
fi

echo "${RESP}"
echo "${RESP}" | grep -q '"status":"ok"'
