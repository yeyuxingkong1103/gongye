#!/usr/bin/env bash
# 停止 Scada-LTS（保留数据卷）
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/scada-lts}"
cd "$APP_DIR"
docker compose stop
docker compose ps
echo "已停止；如需删除容器请执行：docker compose down（数据目录 ./data/mysql 仍保留）"
