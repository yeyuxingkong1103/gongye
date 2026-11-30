#!/usr/bin/env bash
# =============================================================================
# 工单03-1 安装脚本：conda环境 + CUDA检测 + 依赖安装 + 目录初始化
# 特性：set -euo pipefail / 日志落盘 / 幂等判断 / 无conda或CUDA时自动降级
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"          # 工单03-1根目录
LOG_DIR="$WORK_DIR/05_部署/logs"
LOG_FILE="$LOG_DIR/install.log"
ENV_NAME="gongdan03-1"
DONE_MARK="$WORK_DIR/05_部署/.install_done"

mkdir -p "$LOG_DIR" "$WORK_DIR/02_研发/data/cache" "$WORK_DIR/03_测试/截图"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"; }

log "========== 安装开始 =========="
log "工作目录: $WORK_DIR"

# ---------- 幂等判断 ----------
if [[ -f "$DONE_MARK" ]]; then
    log "检测到 .install_done，安装已执行过；如需重装请先删除该标记文件。"
    exit 0
fi

# ---------- conda 环境（不存在则降级为系统Python） ----------
if command -v conda >/dev/null 2>&1; then
    if conda env list | grep -q "^${ENV_NAME}[[:space:]]"; then
        log "conda 环境 $ENV_NAME 已存在，跳过创建。"
    else
        log "创建 conda 环境 $ENV_NAME (python=3.10)..."
        conda create -n "$ENV_NAME" python=3.10 -y >>"$LOG_FILE" 2>&1
        log "conda 环境创建完成。"
    fi
    PY_BIN="conda run -n $ENV_NAME python"
else
    log "未检测到 conda，使用系统 Python（代码已做可选依赖降级）。"
    PY_BIN="python"
fi

# ---------- CUDA / cuDNN 检测 ----------
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    log "CUDA 设备检测通过:"
    nvidia-smi -L >>"$LOG_FILE" 2>&1
    if command -v nvcc >/dev/null 2>&1; then
        log "CUDA 编译器: $(nvcc --version | tail -1)"
    else
        log "未检测到 nvcc，按运行时 CUDA 处理。"
    fi
else
    log "未检测到 GPU/CUDA，使用 CPU 模式；MinerU/Embedding 将走 CPU 推理。"
fi

# ---------- Python 依赖 ----------
log "安装 Python 依赖（Pillow 必需；pandas 失败可降级）..."
set +e
$PY_BIN -m pip install --upgrade pip >>"$LOG_FILE" 2>&1
$PY_BIN -m pip install Pillow >>"$LOG_FILE" 2>&1
PIL_RC=$?
$PY_BIN -m pip install pandas >>"$LOG_FILE" 2>&1
PANDAS_RC=$?
set -e
[[ $PIL_RC -eq 0 ]] && log "Pillow 安装成功。" || log "警告：Pillow 安装失败，制图/截图功能不可用。"
[[ $PANDAS_RC -eq 0 ]] && log "pandas 安装成功，走向量化清洗。" \
                        || log "pandas 安装失败，清洗自动降级为纯 Python 实现（不影响运行）。"

# ---------- 环境自检 ----------
log "运行环境自检..."
$PY_BIN -c "import sys; print('Python', sys.version.split()[0])" >>"$LOG_FILE" 2>&1

# ---------- 完成标记 ----------
date '+%Y-%m-%d %H:%M:%S' > "$DONE_MARK"
log "========== 安装完成 =========="
