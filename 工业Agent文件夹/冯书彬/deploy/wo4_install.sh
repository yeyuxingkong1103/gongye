#!/usr/bin/env bash
# 工单04 安装脚本：幂等检查 Docker/GPU/NVIDIA Container Toolkit 与密钥注入。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="${ROOT}/deploy/logs/wo4_install.log"
mkdir -p "$(dirname "$LOG")"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "INFO 开始工单04私有化部署环境检查"
if command -v docker >/dev/null 2>&1; then
  log "INFO Docker: $(docker --version)"
  docker info >/dev/null 2>&1 && log "INFO 守护进程可用" \
    || log "WARN 守护进程未运行，请先启动 Docker"
else
  log "ERROR 未安装 Docker，无法继续"; exit 1
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  log "INFO GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)"
  docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi >/dev/null 2>&1 \
    && log "INFO NVIDIA Container Toolkit 可用" \
    || log "WARN Toolkit 未就绪，vLLM 无法使用 GPU"
else
  log "WARN 未检测到 GPU；将仅能以 CPU 代理模式运行（不可作为生产验收）"
fi

if [ ! -f "${ROOT}/deploy/.env" ]; then
  cp "${ROOT}/deploy/.env.example" "${ROOT}/deploy/.env"
  log "WARN 已生成 .env 模板，真实密钥必须由密钥管理服务注入后才能上线"
else
  log "INFO .env 已存在，跳过"
fi

log "INFO 检查完成。下一步：./deploy/wo4_start.sh"
