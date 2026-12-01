#!/usr/bin/env bash
# ============================================================
# 一键启动：检查 .env -> 构建/拉取镜像 -> 后台启动 -> 等待健康
# 用法：bash scripts/start.sh
# 兼容：Linux / macOS / Windows Git Bash
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"

cd "$DEPLOY_DIR"

echo "[1/5] 检查环境配置文件 .env ..."
if [[ ! -f "$DEPLOY_DIR/.env" ]]; then
  echo "  未找到 .env，请先执行：cp .env.example .env 并填写占位符（禁止提交真实密钥）" >&2
  exit 1
fi

# 提醒常见占位符未替换（不阻断启动，仅告警）
if grep -Eq 'CHANGE_ME|JWT_SECRET=$|MYSQL_PASSWORD=CHANGE_ME' "$DEPLOY_DIR/.env" 2>/dev/null; then
  echo "  [警告] .env 中仍存在 CHANGE_ME 占位符或空密钥，生产环境必须替换后再启动。" >&2
fi

echo "[2/5] 校验 compose 配置 ..."
docker compose -f "$COMPOSE_FILE" config --quiet

echo "[3/5] 构建/拉取镜像 ..."
if [[ "${BUILD_LOCAL:-0}" == "1" ]]; then
  docker compose -f "$COMPOSE_FILE" build
else
  docker compose -f "$COMPOSE_FILE" pull --ignore-pull-failures || true
fi

echo "[4/5] 启动所有服务（后台）..."
docker compose -f "$COMPOSE_FILE" up -d --remove-orphans

echo "[5/5] 等待服务健康检查（最长 180 秒）..."
bash "$SCRIPT_DIR/healthcheck.sh" || {
  echo "  部分服务未就绪，请查看日志：docker compose -f '$COMPOSE_FILE' logs -f" >&2
  exit 1
}

echo "启动完成。网关地址：http://localhost:${HTTP_PORT:-80}"
