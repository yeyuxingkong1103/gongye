#!/usr/bin/env bash
# ============================================================
# 工单03-4 安装脚本（幂等，可重复执行）
# 功能：环境创建 + CUDA 检测 + Python 依赖安装 + 目录初始化 + 自检
# 作者：工业设备故障智能诊断与工单管理Agent 项目组
# 日期：2026-11-27
# ============================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_DIR="$BASE_DIR/.venv"
LOG_FILE="$BASE_DIR/install.log"
PYTHON_BIN="${PYTHON_BIN:-python}"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

log "===== 工单03-4 安装开始 ====="
log "检测到工作目录: $BASE_DIR"

# --- 1. Python 版本检查 ---
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  log "错误: 未找到 python，请设置 PYTHON_BIN 环境变量"
  exit 1
fi
PY_VER="$($PYTHON_BIN -c 'import sys;print(".".join(map(str,sys.version_info[:3])))')"
log "Python 版本: $PY_VER"
if [[ "${PY_VER%%.*}" -lt 3 ]]; then
  log "错误: 需要 Python 3.10 及以上"
  exit 1
fi

# --- 2. 虚拟环境（幂等） ---
if [[ -d "$ENV_DIR" ]]; then
  log "虚拟环境已存在，跳过创建: $ENV_DIR"
else
  log "创建虚拟环境: $ENV_DIR"
  "$PYTHON_BIN" -m venv "$ENV_DIR"
fi

# 兼容 Windows(Git Bash) 与 Linux/macOS
if [[ -f "$ENV_DIR/Scripts/activate" ]]; then
  # shellcheck disable=SC1091
  source "$ENV_DIR/Scripts/activate"
elif [[ -f "$ENV_DIR/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source "$ENV_DIR/bin/activate"
else
  log "错误: 无法定位虚拟环境激活脚本"
  exit 1
fi

# --- 3. CUDA / cuDNN 检测（可选，演示项目不依赖 GPU） ---
if command -v nvidia-smi >/dev/null 2>&1; then
  log "检测到 NVIDIA GPU:"
  nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | tee -a "$LOG_FILE"
else
  log "未检测到 nvidia-smi；本演示为纯 CPU Mock，跳过 CUDA/cuDNN 依赖"
fi

# --- 4. Python 依赖安装（仅制图/截图需要 Pillow） ---
log "升级 pip 并安装依赖: Pillow"
python -m pip install --quiet --upgrade pip
python -m pip install --quiet "Pillow>=10.0.0"

# --- 5. 目录初始化（幂等） ---
mkdir -p "$BASE_DIR/01_设计/流程图" "$BASE_DIR/01_设计/思维导图" \
         "$BASE_DIR/03_测试/jmeter" "$BASE_DIR/03_测试/截图" "$BASE_DIR/05_部署"
log "目录初始化完成"

# --- 6. 自检 ---
python - <<'PY' | tee -a "$LOG_FILE"
import sys, PIL
from pathlib import Path
base = Path.cwd()
print(f"[自检] Python={sys.version.split()[0]} Pillow={PIL.__version__}")
required = ["02_研发/demo_run.py", "03_测试/test_gongdan03_4.py",
            "02_研发/mock_api_server.py", "01_设计/接口文档.md"]
for rel in required:
    print(f"[自检] {rel}: {'OK' if (base/rel).exists() else 'MISSING'}")
PY

log "===== 工单03-4 安装完成 ====="
log "下一步: bash 05_部署/start.sh"
