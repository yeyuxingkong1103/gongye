#!/usr/bin/env bash
# =============================================================================
# 工单02 · 安装脚本 install.sh
# 用途：conda 环境创建 + CUDA/cuDNN 检测 + pip 依赖安装 + 目录初始化
# 特性：set -euo pipefail / 日志留痕 / 幂等判断
# =============================================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_FILE="${BASE_DIR}/05_部署/install.log"
ENV_NAME="${ENV_NAME:-gongdan02}"
PYTHON_VER="3.10"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "${LOG_FILE}"
}

mkdir -p "$(dirname "${LOG_FILE}")"
log "===== 开始安装工单02 MVP 环境 ====="
log "项目根目录: ${BASE_DIR}"

# ---------- 1. CUDA / cuDNN 检测（仅记录，不阻断；MVP 为纯 CPU 演示） ----------
if command -v nvidia-smi >/dev/null 2>&1; then
    log "检测到 NVIDIA GPU:"
    nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | tee -a "${LOG_FILE}" || true
else
    log "未检测到 nvidia-smi：MVP 使用纯 CPU Mock 向量检索，可继续安装。"
fi

# ---------- 2. conda 环境创建（幂等） ----------
if command -v conda >/dev/null 2>&1; then
    if conda env list | grep -q "^${ENV_NAME}[[:space:]]"; then
        log "conda 环境 ${ENV_NAME} 已存在，跳过创建。"
    else
        log "创建 conda 环境 ${ENV_NAME} (python=${PYTHON_VER}) ..."
        conda create -n "${ENV_NAME}" python="${PYTHON_VER}" -y 2>&1 | tee -a "${LOG_FILE}"
    fi
    # shellcheck disable=SC1091
    eval "$(conda shell.bash hook)"
    conda activate "${ENV_NAME}"
else
    log "未检测到 conda，使用当前 Python 环境（需自行保证 >=3.10）。"
fi

# ---------- 3. pip 依赖安装（幂等：缺失才装） ----------
REQUIRED=("streamlit>=1.30" "langchain>=0.1" "pillow>=10" "numpy>=1.24")
for pkg in "${REQUIRED[@]}"; do
    name="${pkg%%[*>=]*}"
    if ! python -c "import ${name//-/_}" >/dev/null 2>&1; then
        log "安装依赖: ${pkg}"
        python -m pip install "${pkg}" 2>&1 | tee -a "${LOG_FILE}"
    else
        log "依赖已存在: ${name}"
    fi
done

# ---------- 4. 目录与数据初始化 ----------
mkdir -p "${BASE_DIR}/01_设计/流程图" "${BASE_DIR}/01_设计/思维导图" \
         "${BASE_DIR}/02_研发" "${BASE_DIR}/03_测试/jmeter" "${BASE_DIR}/03_测试/截图" \
         "${BASE_DIR}/04_优化" "${BASE_DIR}/05_部署"
log "目录结构已就绪。"

# 缺失数据时自动生成（幂等）
if [ ! -f "${BASE_DIR}/02_研发/golden_test_set.jsonl" ]; then
    log "生成黄金测试集 ..."
    python "${BASE_DIR}/02_研发/golden_dataset.py" 2>&1 | tee -a "${LOG_FILE}"
fi
if [ ! -f "${BASE_DIR}/02_研发/badcases_pool.jsonl" ]; then
    log "生成评测报告与 Badcase 池 ..."
    python "${BASE_DIR}/02_研发/eval_pipeline.py" 2>&1 | tee -a "${LOG_FILE}"
fi

log "===== 安装完成：bash 05_部署/start.sh 启动白盒调试台 ====="
