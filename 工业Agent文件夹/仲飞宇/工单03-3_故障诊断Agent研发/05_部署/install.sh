#!/usr/bin/env bash
#
# 安装脚本：工单03-3 诊断Agent 环境部署
# 功能：conda 环境创建 + CUDA 检测 + pip 依赖安装 + 目录初始化
# 特性：set -euo pipefail 严格模式、幂等、日志、错误早停
# 用法：bash install.sh
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_FILE="$SCRIPT_DIR/install.log"
ENV_NAME="diag-agent"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

log "===== 开始安装 工单03-3 诊断Agent ====="

# 1) 检测 conda（幂等：已存在则复用）
if command -v conda >/dev/null 2>&1; then
  log "conda 已安装: $(conda --version)"
else
  log "WARN: 未检测到 conda，将使用系统 Python（建议安装 Miniconda3）"
fi

# 2) 创建/复用 conda 环境
if command -v conda >/dev/null 2>&1; then
  if conda env list | grep -q "^${ENV_NAME} "; then
    log "conda 环境 ${ENV_NAME} 已存在，跳过创建"
  else
    log "创建 conda 环境 ${ENV_NAME} (python=3.11)"
    conda create -y -n "$ENV_NAME" python=3.11 >>"$LOG_FILE" 2>&1
  fi
  eval "$(conda shell.bash hook)"
  conda activate "$ENV_NAME"
  log "已激活环境: ${ENV_NAME}"
fi

# 3) CUDA 检测（有 GPU 则提示，无则 CPU 模式）
if command -v nvidia-smi >/dev/null 2>&1; then
  log "检测到 GPU:"
  nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | tee -a "$LOG_FILE"
  log "提示：如需 GPU 推理，请按 cuda 版本安装 torch（见部署说明.md）"
else
  log "未检测到 GPU，将以 CPU/Mock 模式运行（演示场景足够）"
fi

# 4) 安装 pip 依赖（幂等）
log "安装 Python 依赖..."
python -m pip install --upgrade pip >>"$LOG_FILE" 2>&1 || true
python -m pip install fastapi "uvicorn[standard]" pydantic langgraph >>"$LOG_FILE" 2>&1
log "依赖安装完成"

# 5) 目录初始化（幂等）
mkdir -p "$ROOT_DIR/03_测试/截图" "$ROOT_DIR/03_测试/jmeter" "$ROOT_DIR/01_设计/流程图" "$ROOT_DIR/01_设计/思维导图"
log "目录初始化完成"

# 6) 自检：导入核心模块
cd "$ROOT_DIR/02_研发"
python -c "from diagnosis_graph import DiagnosisGraph; from safety_guard import SafetyGuard; print('SELF-CHECK OK')" >>"$LOG_FILE" 2>&1
log "自检通过"

log "===== 安装完成，日志: $LOG_FILE ====="
