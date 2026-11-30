#!/usr/bin/env bash
# =============================================================================
# 工单04 安装脚本：conda 环境 + CUDA 检测 + vLLM + Docker + 目录初始化
# 特性：set -euo pipefail、日志留存、幂等判断（重复执行安全）
# 用法：bash 05_部署/install.sh
# 注意：生产环境的 CUDA/vLLM 安装须以客户实际 GPU 驱动版本为准；无 GPU 时自动进入 MOCK 演示模式
# =============================================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_ROOT="$(cd "$BASE_DIR/../.." && pwd)"
LOG_FILE="$BASE_DIR/install.log"
ENV_NAME="gongdan04"
DONE_MARK="$BASE_DIR/.install_done"
COMPOSE_FILE="$BASE_DIR/02_研发/docker-compose.yml"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }
die() { log "ERROR: $*"; exit 1; }
cmd_exists() { command -v "$1" >/dev/null 2>&1; }

log "===== 工单04 安装开始 ====="
log "BASE_DIR=$BASE_DIR  PROJECT_ROOT=$PROJECT_ROOT"

# --- 幂等判断：已安装则直接跳过 ---
if [[ -f "$DONE_MARK" ]]; then
    log "检测到 $DONE_MARK，安装已执行过（幂等跳过）。如需重装请删除该标记。"
    exit 0
fi

# --- 1. conda 环境 ---
if cmd_exists conda; then
    if conda env list | grep -q "^${ENV_NAME} "; then
        log "conda 环境 $ENV_NAME 已存在，跳过创建（幂等）。"
    else
        log "创建 conda 环境 $ENV_NAME (python=3.11)..."
        conda create -y -n "$ENV_NAME" python=3.11
    fi
    # shellcheck disable=SC1091
    eval "$(conda shell.bash hook)"
    conda activate "$ENV_NAME"
else
    log "WARN: 未检测到 conda。请先安装 Miniconda，或在无 conda 环境中使用系统 Python。"
fi

# --- 2. CUDA 检测（无 GPU 时进入 MOCK 演示模式，不伪造硬件） ---
if cmd_exists nvidia-smi && nvidia-smi >/dev/null 2>&1; then
    log "CUDA GPU 检测通过："
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | tee -a "$LOG_FILE"
else
    log "WARN: 未检测到物理 GPU。进入 MOCK/DEMO 模式；量化数据须标注非实测，禁止编造。"
    export GANDAO04_MOCK_MODE=1
fi

# --- 3. Python 依赖（锁定版本，禁止 latest） ---
REQ_FILE="$PROJECT_ROOT/requirements.txt"
if [[ -f "$REQ_FILE" ]]; then
    log "安装 Python 依赖（版本锁定）..."
    python -m pip install --upgrade pip
    python -m pip install -r "$REQ_FILE"
else
    log "WARN: 未找到 $REQ_FILE，跳过依赖安装（教学演示可继续）。"
fi

# --- 4. vLLM（仅在有 GPU 时安装，避免无 GPU 环境安装失败） ---
if [[ "${GANDAO04_MOCK_MODE:-0}" != "1" ]]; then
    log "安装 vLLM（GPU 模式）..."
    python -m pip install "vllm==0.6.3"
else
    log "MOCK 模式：跳过 vLLM 安装，使用 02_研发 的 Mock 推理网关。"
fi

# --- 5. Docker / Compose 检测 ---
if cmd_exists docker; then
    log "Docker 版本：$(docker --version)"
    docker compose version 2>/dev/null || log "WARN: docker compose 插件未安装，离线部署验证需补充。"
else
    log "WARN: 未检测到 Docker。容器化部署需先安装 Docker Engine 24+。"
fi

# --- 6. 目录初始化 ---
mkdir -p "$BASE_DIR/03_测试/截图" "$BASE_DIR/03_测试/jmeter" "$BASE_DIR/logs" "$BASE_DIR/backup"
[[ -f "$COMPOSE_FILE" ]] && log "Compose 配置就绪：$COMPOSE_FILE"

touch "$DONE_MARK"
log "===== 工单04 安装完成（标记：$DONE_MARK）====="
