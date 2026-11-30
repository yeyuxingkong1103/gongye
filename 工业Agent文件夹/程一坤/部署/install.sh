#!/usr/bin/env bash
# =============================================================================
# 环境安装脚本（Linux / Ubuntu 20.04+ / CentOS 8+）
# 用途：从零安装 Miniconda → 创建 conda 环境 → 装 CUDA/cuDNN（GPU 机）→ Python 依赖
# 用法：bash install.sh [--cpu | --gpu]
# --cpu : 无卡机（MySQL/Milvus/后端/爬虫），不装 CUDA
# --gpu : GPU 机（vLLM 推理），装 CUDA 12.1 + cuDNN 8（按驱动择版本）
# 幂等：重复执行不会重复安装 conda；conda env 已存在则跳过创建。
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")" # 始终以 部署/ 为工作目录

MODE="${1:---gpu}" # 默认 GPU 模式
ENV_NAME="industrial-agent" # conda 环境名（与文档一致）
PY_VER="3.10" # 固定 Python 版本，避免漂移
MINICONDA_DIR="$HOME/miniconda3" # conda 安装根目录
REQ_FILE="$(dirname "$0")/../研发/requirements.txt" # 依赖锁定清单（版本唯一口径）

log() { echo "[$(date +'%F %T')] $*"; } # 统一日志时间戳

# ---------- 1. 安装 Miniconda（幂等） ----------
install_conda() {
  if [ -x "$MINICONDA_DIR/bin/conda" ]; then
    log "✓ Miniconda 已存在，跳过：$MINICONDA_DIR"
  else
    log "→ 下载并静默安装 Miniconda..."
    local installer="/tmp/miniconda.sh"
    # 清华镜像加速（国内生产环境）；如用官方源改 URL 即可
    curl -fsSL https://mirrors.tuna.tsinghua.edu.cn/anaconda/miniconda/Miniconda3-latest-Linux-x86_64.sh -o "$installer"
    bash "$installer" -b -p "$MINICONDA_DIR" # -b 批处理，无交互
    rm -f "$installer"
    log "✓ Miniconda 安装完成"
  fi
  export PATH="$MINICONDA_DIR/bin:$PATH"
  conda config --set auto_activate_base false # 不自动激活 base，避免污染
}

# ---------- 2. 创建 conda 环境（幂等） ----------
create_env() {
  if conda env list | grep -qw "$ENV_NAME"; then
    log "✓ conda 环境 $ENV_NAME 已存在，跳过创建"
  else
    log "→ 创建 conda 环境 $ENV_NAME (python=$PY_VER)..."
    conda create -y -n "$ENV_NAME" python="$PY_VER" pip
    log "✓ 环境创建完成"
  fi
}

# ---------- 3. 安装 CUDA / cuDNN（仅 GPU 机） ----------
install_cuda() {
  if [ "$MODE" != "--gpu" ]; then
    log "→ CPU 模式：跳过 CUDA 安装"
    return
  fi
  log "→ 检测 NVIDIA 驱动..."
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    log "⚠ 未检测到 nvidia-smi，跳过 CUDA（脚本将继续，但 GPU 推理不可用）"
    return
  fi
  local drv
  drv=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)
  log " 驱动版本：$drv"
  # 策略：优先用 conda 的 cudatoolkit（不污染系统 /usr/local），版本与 torch 匹配
  if conda list -n "$ENV_NAME" | grep -q '^cudatoolkit'; then
    log "✓ cudatoolkit 已存在，跳过"
  else
    log "→ 通过 conda 安装 cudatoolkit=12.1 + cudnn（隔离，不动系统驱动）..."
    conda install -y -n "$ENV_NAME" -c nvidia cudatoolkit=12.1 cudnn=8.9
    log "✓ CUDA/cuDNN 安装完成（conda 隔离）"
  fi
}

# ---------- 4. 安装 Python 依赖（锁定版本） ----------
install_python_deps() {
  log "→ 安装 Python 依赖（来源：$REQ_FILE）..."
  if [ ! -f "$REQ_FILE" ]; then
    log "✗ 依赖文件不存在：$REQ_FILE"; exit 1
  fi
  # 用环境内 pip 安装，pip 升级避免老版本解析失败
  conda run -n "$ENV_NAME" pip install -q --upgrade pip setuptools wheel
  conda run -n "$ENV_NAME" pip install -r "$REQ_FILE"
  # GPU 机额外安装 CUDA 版 torch（覆盖 requirements 里的 CPU 通用版）
  if [ "$MODE" = "--gpu" ]; then
    log "→ GPU 机：安装 CUDA 12.1 版 torch..."
    conda run -n "$ENV_NAME" pip install -q torch --index-url https://download.pytorch.org/whl/cu121 || \
      log "⚠ CUDA torch 安装失败（可能被网络拦截），保留通用版"
  fi
  log "✓ Python 依赖安装完成"
}

# ---------- 5. 安装 Docker / NVIDIA Container Toolkit（部署依赖） ----------
install_docker() {
  if command -v docker >/dev/null 2>&1; then
    log "✓ Docker 已存在，跳过"
  else
    log "→ 安装 Docker CE..."
    curl -fsSL https://get.docker.com | sh
    systemctl enable --now docker
    log "✓ Docker 安装完成"
  fi
  if [ "$MODE" = "--gpu" ] && ! dpkg -l 2>/dev/null | grep -q nvidia-container-toolkit; then
    log "→ 安装 NVIDIA Container Toolkit（让容器可用 GPU）..."
    curl -fsSL https://nvidia.github.io/nvidia-docker/gpgkey | apt-key add - 2>/dev/null || true
    apt-get install -y -qq nvidia-container-toolkit 2>/dev/null || \
      yum install -y nvidia-container-toolkit 2>/dev/null || \
      log "⚠ Toolkit 安装失败，vLLM GPU 容器可能无法启动"
    systemctl restart docker 2>/dev/null || true
  fi
}

# ---------- 主流程 ----------
main() {
  log "========== 环境安装开始（模式：$MODE）=========="
  install_conda
  create_env
  install_cuda
  install_python_deps
  install_docker
  log "========== 环境安装完成 =========="
  log "激活环境：conda activate $ENV_NAME"
  log "下一步：bash start.sh 启动全部服务"
}
main "$@"
