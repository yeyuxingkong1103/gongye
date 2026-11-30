#!/usr/bin/env bash
# =============================================================================
# 工单03-2 安装脚本：环境检测 + 依赖安装 + 目录初始化（幂等）
# 用法：bash 05_部署/install.sh
# =============================================================================
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$BASE/05_部署/install.log"
mkdir -p "$(dirname "$LOG")"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"
}

log "========== 工单03-2 安装开始 =========="

# --- 1. Python 版本检测 ---
PY_BIN="$(command -v python3 || command -v python || true)"
if [[ -z "$PY_BIN" ]]; then
    log "[ERROR] 未找到 Python3，请先安装 Python 3.10+"
    exit 1
fi
log "Python: $($PY_BIN --version 2>&1) ($PY_BIN)"

# --- 2. CUDA / cuDNN 检测（仅记录，演示替身无需 GPU） ---
if command -v nvidia-smi >/dev/null 2>&1; then
    log "[GPU] 检测到 NVIDIA 设备：$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
else
    log "[GPU] 未检测到 nvidia-smi，使用 CPU 演示替身模式"
fi

# --- 3. 幂等创建虚拟环境 ---
VENV="$BASE/.venv"
if [[ -x "$VENV/bin/python" ]] || [[ -x "$VENV/Scripts/python.exe" ]]; then
    log "[SKIP] 虚拟环境已存在，跳过创建"
else
    log "创建虚拟环境: $VENV"
    "$PY_BIN" -m venv "$VENV"
fi

# 兼容 Windows Git Bash 的 Scripts 目录
if [[ -x "$VENV/Scripts/python.exe" ]]; then
    VENV_PY="$VENV/Scripts/python.exe"
    VENV_PIP="$VENV/Scripts/pip.exe"
else
    VENV_PY="$VENV/bin/python"
    VENV_PIP="$VENV/bin/pip"
fi

# --- 4. 轻量依赖安装（演示仅需 Pillow；生产请装完整 requirements.txt） ---
log "安装演示依赖 Pillow..."
"$VENV_PIP" install --quiet Pillow || \
    log "[WARN] venv 安装失败，将使用系统 Python 运行（需预装 Pillow）"

# --- 5. 目录初始化 ---
mkdir -p "$BASE/02_研发/logs" "$BASE/02_研发/configs/retrieval" \
         "$BASE/03_测试/截图" "$BASE/03_测试/jmeter" \
         "$BASE/01_设计/流程图" "$BASE/01_设计/思维导图"
log "目录初始化完成"

# --- 6. 安装验证 ---
"$VENV_PY" -c "from PIL import Image; print('PIL OK')" >>"$LOG" 2>&1 || \
    log "[WARN] PIL 校验失败，请手动 pip install Pillow"

log "========== 安装完成 =========="
