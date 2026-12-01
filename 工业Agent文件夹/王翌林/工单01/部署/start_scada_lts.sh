#!/usr/bin/env bash
# 启动 Scada-LTS
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/scada-lts}"
cd "$APP_DIR"
docker compose up -d
docker compose ps
echo "访问：http://localhost:${HTTP_PORT:-8080}/Scada-LTS/"
