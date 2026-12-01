#!/usr/bin/env bash
# 安装脚本：工单01所需运行环境（可选 Python/conda/CUDA 检查 + Scada-LTS 镜像）
# 幂等：已存在的 conda 环境、已拉取的镜像不会重复创建/拉取
# 日志：deploy/logs/install.log
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${PROJECT_DIR}/deploy/logs"
LOG_FILE="${LOG_DIR}/install.log"
mkdir -p "${LOG_DIR}"

log() {
  # 统一日志格式：时间戳 + 级别 + 内容
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "${LOG_FILE}"
}

log "INFO 开始安装检查，项目目录=${PROJECT_DIR}"

# 1. Docker 检查：Scada-LTS 依赖 docker compose
if command -v docker >/dev/null 2>&1; then
  log "INFO 检测到 docker: $(docker --version)"
  if docker info >/dev/null 2>&1; then
    log "INFO Docker 守护进程可用"
  else
    log "WARN Docker 守护进程未运行；请在启动脚本执行前手动启动 Docker Desktop / dockerd"
  fi
else
  log "WARN 未检测到 docker；Scada-LTS 无法部署，请先安装 Docker"
fi

# 2. conda 环境（可选）：工程脚本仅需 Python 标准库 + openpyxl
if command -v conda >/dev/null 2>&1; then
  if conda env list | grep -q '^industrial-agent '; then
    log "INFO conda 环境 industrial-agent 已存在，跳过创建"
  else
    log "INFO 创建 conda 环境 industrial-agent (python=3.11)"
    conda create -y -n industrial-agent python=3.11 >>"${LOG_FILE}" 2>&1
  fi
else
  log "INFO 未检测到 conda；当前阶段脚本使用系统 Python 即可，跳过"
fi

# 3. CUDA 检查（可选）：工单01为 CPU 阶段，不强制 GPU
if command -v nvidia-smi >/dev/null 2>&1; then
  log "INFO 检测到 NVIDIA 设备：$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
else
  log "INFO 未检测到 NVIDIA 设备；工单01不需要 CUDA，跳过"
fi

# 4. Python 依赖：幂等安装
if command -v python >/dev/null 2>&1; then
  python -m pip install --quiet 'openpyxl>=3.1.0' >>"${LOG_FILE}" 2>&1 \
    && log "INFO Python 依赖 openpyxl 已就绪" \
    || log "WARN openpyxl 安装失败，请检查网络或换源"
else
  log "WARN 未检测到 python，无法验证脚本依赖"
fi

log "INFO 安装检查完成，日志：${LOG_FILE}"
