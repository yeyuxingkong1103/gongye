#!/usr/bin/env bash
# =============================================================================
# 工业诊断 Agent 安装脚本（Linux / 离线私有化环境）
# 功能：conda 环境创建、CUDA 检测、PyTorch 安装、依赖与模型准备、索引构建
# 用法：bash deploy/install.sh [--offline]
# =============================================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

ENV_NAME="${IA_ENV_NAME:-industrial-agent}"
PY_VERSION="${IA_PY_VERSION:-3.10}"
OFFLINE="${1:-}"

log() { echo -e "\033[1;32m[install]\033[0m $*"; }
warn() { echo -e "\033[1;33m[warn]\033[0m $*"; }
fail() { echo -e "\033[1;31m[error]\033[0m $*"; exit 1; }

# 1) 检查 conda
command -v conda >/dev/null 2>&1 || fail "未找到 conda，请先安装 Miniconda/Anaconda"
eval "$(conda shell.bash hook)"

# 2) 创建/复用环境
if ! conda env list | awk '{print $1}' | grep -qx "$ENV_NAME"; then
  log "创建 conda 环境 $ENV_NAME (python=$PY_VERSION)"
  conda create -y -n "$ENV_NAME" "python=$PY_VERSION"
else
  log "复用已存在的 conda 环境 $ENV_NAME"
fi
conda activate "$ENV_NAME"

# 3) 检测 GPU / CUDA
CUDA_TAG="cpu"
if command -v nvidia-smi >/dev/null 2>&1; then
  DRIVER_CUDA="$(nvidia-smi | grep -oP 'CUDA Version: \K[0-9]+\.[0-9]+' | head -n1 || true)"
  log "检测到 NVIDIA 驱动，支持 CUDA ${DRIVER_CUDA:-unknown}"
  # 按驱动能力选择 PyTorch 轮子（向下兼容）
  case "${DRIVER_CUDA%%.*}" in
    12) CUDA_TAG="cu121" ;;
    11) CUDA_TAG="cu118" ;;
    *)  CUDA_TAG="cu118" ;;
  esac
else
  warn "未检测到 GPU，将安装 CPU 版 PyTorch（推理时延会显著上升）"
fi

# 4) 安装依赖（离线模式仅允许本地 wheel 源）
PIP_ARGS=""
if [[ "$OFFLINE" == "--offline" ]]; then
  PIP_ARGS="--no-index --find-links=$PROJECT_ROOT/wheels"
  log "离线安装模式：使用 $PROJECT_ROOT/wheels"
fi

log "安装 PyTorch ($CUDA_TAG)"
if command -v pip >/dev/null 2>&1; then
  if [[ "$OFFLINE" == "--offline" ]]; then
    pip install $PIP_ARGS torch torchvision torchaudio
  else
    pip install torch torchvision torchaudio --index-url "https://download.pytorch.org/whl/$CUDA_TAG"
  fi
fi

log "安装项目依赖"
pip install $PIP_ARGS -r requirements.txt

# 5) 模型准备（BGE 向量模型 + BGE Reranker）
MODEL_DIR="$PROJECT_ROOT/storage/models"
mkdir -p "$MODEL_DIR"
if [[ "$OFFLINE" != "--offline" ]]; then
  if python -c "import modelscope" >/dev/null 2>&1; then
    log "从 ModelScope 拉取 BGE 模型（国内源）"
    python - <<'PY'
from modelscope.hub.snapshot_download import snapshot_download
snapshot_download("BAAI/bge-large-zh-v1.5", local_dir="storage/models/bge-large-zh-v1.5")
snapshot_download("BAAI/bge-reranker-large", local_dir="storage/models/bge-reranker-large")
print("模型下载完成")
PY
  else
    warn "未安装 modelscope，跳过自动下载；请手工放置模型到 storage/models/"
  fi
fi

# 6) 配置与索引
[[ -f .env ]] || cp deploy/.env.example .env
log "构建知识索引（解析 -> 切块 -> 向量化 -> HNSW）"
python -m src.knowledge.indexer

log "安装完成。启动：bash deploy/start.sh；停止：bash deploy/stop.sh"
