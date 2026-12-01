#!/usr/bin/env bash
# 结束脚本：停止 Scada-LTS 容器（不删除数据与镜像）
# 幂等：容器未运行时直接记录并退出
# 日志：deploy/logs/stop.log
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${PROJECT_DIR}/deploy/logs"
LOG_FILE="${LOG_DIR}/stop.log"
COMPOSE_FILE="${PROJECT_DIR}/deploy/docker-compose.yml"
mkdir -p "${LOG_DIR}"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "${LOG_FILE}"
}

log "INFO 尝试停止 Scada-LTS"

if ! command -v docker >/dev/null 2>&1; then
  log "WARN 未检测到 docker，无需停止"
  exit 0
fi

if ! docker info >/dev/null 2>&1; then
  log "WARN Docker 守护进程未运行，无需停止"
  exit 0
fi

if [ ! -f "${COMPOSE_FILE}" ]; then
  log "WARN 未找到 ${COMPOSE_FILE}，无需停止"
  exit 0
fi

if docker compose -f "${COMPOSE_FILE}" ps --status running 2>/dev/null | grep -q 'scadalts'; then
  docker compose -f "${COMPOSE_FILE}" stop >>"${LOG_FILE}" 2>&1
  log "INFO 已执行停止命令（数据卷与镜像保留）"
else
  log "INFO 容器未运行，无需停止"
fi
