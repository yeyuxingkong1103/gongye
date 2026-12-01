#!/usr/bin/env bash
# 启动脚本：启动 Scada-LTS（mysql + scadalts + hivemq）
# 幂等：容器已运行则跳过；已存在但未运行则 start
# 日志：deploy/logs/start.log
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${PROJECT_DIR}/deploy/logs"
LOG_FILE="${LOG_DIR}/start.log"
COMPOSE_FILE="${PROJECT_DIR}/deploy/docker-compose.yml"
mkdir -p "${LOG_DIR}"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "${LOG_FILE}"
}

log "INFO 尝试启动 Scada-LTS"

if ! command -v docker >/dev/null 2>&1; then
  log "ERROR 未检测到 docker，启动失败"
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  log "ERROR Docker 守护进程未运行，启动失败；请先启动 Docker Desktop / dockerd"
  exit 1
fi

if [ ! -f "${COMPOSE_FILE}" ]; then
  log "ERROR 未找到 ${COMPOSE_FILE}，启动失败"
  exit 1
fi

# docker compose 已存在则只启动，不重复 up --force-recreate
if docker compose -f "${COMPOSE_FILE}" ps --status running 2>/dev/null | grep -q 'scadalts'; then
  log "INFO Scada-LTS 容器已在运行，跳过启动"
else
  log "INFO 执行 docker compose up -d"
  docker compose -f "${COMPOSE_FILE}" up -d >>"${LOG_FILE}" 2>&1
  log "INFO 启动命令已执行"
fi

log "INFO 探活检查：http://localhost:8080/Scada-LTS"
if curl -fsS --max-time 10 http://localhost:8080/Scada-LTS >/dev/null 2>&1; then
  log "INFO 服务可访问，请补采运行截图到 test/screenshots/"
else
  log "WARN 服务暂不可访问，请查看 ${LOG_FILE} 与 docker compose logs"
fi
