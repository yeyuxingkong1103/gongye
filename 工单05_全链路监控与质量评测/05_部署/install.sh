#!/usr/bin/env bash
# =============================================================================
# 工单05 安装脚本：conda 环境 + CUDA 检测 + pip 依赖 + 目录初始化（幂等）
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/05_部署/logs"
LOG_FILE="$LOG_DIR/install.log"
ENV_NAME="gd05"

mkdir -p "$LOG_DIR"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

log "========== 工单05 安装开始 =========="
log "项目根目录: $ROOT"

# ---------- 1. conda 环境创建（幂等） ----------
if command -v conda >/dev/null 2>&1; then
    if conda env list | grep -q "^${ENV_NAME}[[:space:]]"; then
        log "conda 环境 $ENV_NAME 已存在，跳过创建"
    else
        log "创建 conda 环境 $ENV_NAME (python=3.13)"
        conda create -y -n "$ENV_NAME" python=3.13
    fi
    eval "$(conda shell.bash hook 2>/dev/null || true)"
    conda activate "$ENV_NAME" || true
else
    log "未检测到 conda，使用当前系统 Python（需 >=3.10）"
fi

# ---------- 2. CUDA / cuDNN 检测（仅告警，不阻断CPU环境） ----------
if command -v nvidia-smi >/dev/null 2>&1; then
    log "检测到 GPU: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
else
    log "未检测到 nvidia-smi：当前为 CPU 演示环境，评测桩不依赖 CUDA"
fi
if python -c "import torch" >/dev/null 2>&1; then
    python -c "import torch; print('torch CUDA available:', torch.cuda.is_available())" | tee -a "$LOG_FILE"
else
    log "未安装 torch：本工单评测链无需 torch"
fi

# ---------- 3. pip 依赖安装（幂等） ----------
log "检查并安装 pip 依赖"
python - <<'PY' | tee -a "$LOG_FILE"
import importlib.util, subprocess, sys
need = {"PIL": "pillow>=10.0"}
for mod, pkg in need.items():
    if importlib.util.find_spec(mod) is None:
        print("安装缺失依赖:", pkg)
        subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
    else:
        print("依赖已存在:", mod)
PY

# ---------- 4. 目录与数据初始化 ----------
mkdir -p "$ROOT/02_研发" "$ROOT/03_测试/截图" "$LOG_DIR"
log "目录初始化完成"
if [ ! -f "$ROOT/02_研发/golden_test_set.jsonl" ]; then
    log "金测集缺失，执行生成"
    (cd "$ROOT/02_研发" && python generate_golden.py)
else
    log "金测集已存在，跳过生成"
fi
log "========== 工单05 安装完成 =========="
