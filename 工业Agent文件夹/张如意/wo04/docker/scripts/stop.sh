#!/usr/bin/env bash
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
docker compose -f "$D/docker-compose.yml" down --remove-orphans
echo "[WO04] 已停止（数据卷保留）"
