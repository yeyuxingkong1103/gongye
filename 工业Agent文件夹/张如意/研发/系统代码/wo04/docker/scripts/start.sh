#!/usr/bin/env bash
# 一键启动（须 daemon 已启动、.env 与离线镜像/权重已就绪）
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
test -f "$D/.env" || { echo "缺少 $D/.env（密钥不得入库）"; exit 1; }
docker compose -f "$D/docker-compose.yml" config -q
docker compose -f "$D/docker-compose.yml" up -d
bash "$D/scripts/healthcheck.sh"
