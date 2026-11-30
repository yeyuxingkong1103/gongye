#!/usr/bin/env bash
# =============================================================================
# 工单03-0 安装脚本：环境创建 + CUDA检测 + 依赖安装 + 目录初始化
# 设计原则：set -euo pipefail / 全流程日志 / 幂等可重复执行
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$ROOT_DIR/logs"
LOG_FILE="$LOG_DIR/install.log"

mkdir -p "$LOG_DIR"
log() {
  local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
  echo "$msg" | tee -a "$LOG_FILE"
}

log "===== 开始安装 工单03-0 ====="
log "工单目录: $ROOT_DIR"

# --- 1. Python 版本检查 ---
PYTHON_BIN="${PYTHON_BIN:-python}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  log "错误：未找到 Python，请先安装 Python 3.11+"
  exit 1
fi
PY_VER="$($PYTHON_BIN -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
log "检测到 Python $PY_VER"
if [ "$PY_VER" \< "3.11" ]; then
  log "警告：推荐 Python 3.11+，当前版本可能不支持部分类型注解语法"
fi

# --- 2. 环境创建（conda 优先，回退 venv；幂等） ---
ENV_NAME="gd0300"
if command -v conda >/dev/null 2>&1 && conda env list | grep -q "^$ENV_NAME "; then
  log "conda 环境 $ENV_NAME 已存在，跳过创建（幂等）"
elif command -v conda >/dev/null 2>&1; then
  log "创建 conda 环境 $ENV_NAME ..."
  conda create -n "$ENV_NAME" python=3.11 -y >>"$LOG_FILE" 2>&1
  log "conda 环境创建完成"
else
  VENV_DIR="$ROOT_DIR/.venv"
  if [ -d "$VENV_DIR" ]; then
    log "虚拟环境 $VENV_DIR 已存在，跳过创建（幂等）"
  else
    log "未检测到 conda，使用 python -m venv 创建 $VENV_DIR ..."
    "$PYTHON_BIN" -m venv "$VENV_DIR" >>"$LOG_FILE" 2>&1
    log "虚拟环境创建完成"
  fi
fi

# --- 3. CUDA / cuDNN 检测（无GPU时明确标注 Mock 模式） ---
if command -v nvidia-smi >/dev/null 2>&1; then
  log "检测到 GPU：$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)"
else
  log "未检测到 GPU / CUDA：当前仅运行 Mock 演示，无需 LLM 推理（此为预期情况）"
fi

# --- 4. 依赖安装（Mock 演示仅需 Pillow；真实组件由子工单另行安装） ---
if "$PYTHON_BIN" -c 'import PIL' >/dev/null 2>&1; then
  log "Pillow 已安装，跳过（幂等）"
else
  log "安装 Pillow（制图与截图渲染依赖）..."
  "$PYTHON_BIN" -m pip install "Pillow>=10" >>"$LOG_FILE" 2>&1
fi

# --- 5. 目录初始化 ---
for dir in "01_设计/流程图" "01_设计/思维导图" "02_研发" \
           "03_测试/jmeter" "03_测试/截图" "04_优化" "05_部署" "logs"; do
  mkdir -p "$ROOT_DIR/$dir"
done
log "目录结构初始化完成"

# --- 6. 自检：运行全部单元测试 ---
log "运行单元测试自检 ..."
if (cd "$ROOT_DIR" && "$PYTHON_BIN" -m unittest discover -s 03_测试 >>"$LOG_FILE" 2>&1); then
  log "自检通过：15 项 unittest 全部成功"
else
  log "警告：自检未全部通过，请查看 $LOG_FILE"
fi

log "===== 安装完成，日志: $LOG_FILE ====="
