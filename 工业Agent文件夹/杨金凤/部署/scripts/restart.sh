#!/usr/bin/env bash
# ============================================================
# 一键重启：先 down 再 up，确保 compose/.env 变更生效
# 用法：bash scripts/restart.sh
# 注意：重启会短暂中断服务，请在灰度/维护窗口执行。
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
cd "$DEPLOY_DIR"

if [[ ! -f "$DEPLOY_DIR/.env" ]]; then
  echo "未找到 .env，请先执行：cp .env.example .env" >&2
  exit 1
fi

echo "[1/3] 停止当前服务 ..."
docker compose -f "$COMPOSE_FILE" down --remove-orphans

echo "[2/3] 重新启动 ..."
docker compose -f "$COMPOSE_FILE" up -d

echo "[3/3] 等待健康 ..."
bash "$SCRIPT_DIR/healthcheck.sh"

echo "重启完成。"
