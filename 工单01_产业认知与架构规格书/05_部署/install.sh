#!/usr/bin/env bash
# =============================================================================
# 工单01 安装脚本：conda 环境 + CUDA/cuDNN 检测 + pip 依赖 + 目录初始化
# 特性：set -euo pipefail 严格模式；日志落盘；全部步骤幂等（可重复执行）。
# 说明：conda / GPU 驱动是否为 UNKNOWN（取决于现场环境），脚本会自动探测并降级。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
WORK_DIR="$(cd "${PROJECT_DIR}/.." && pwd)"
LOG_FILE="${SCRIPT_DIR}/install.log"
ENV_NAME="gongdan01"

# 日志：同时输出到控制台与文件（tee 追加，不覆盖历史）
exec > >(tee -a "${LOG_FILE}") 2>&1
echo "===== 工单01 安装开始 $(date '+%Y-%m-%d %H:%M:%S') ====="
echo "脚本目录: ${SCRIPT_DIR}"
echo "工单目录: ${PROJECT_DIR}"

# --- 1. conda 环境（幂等）---
if command -v conda >/dev/null 2>&1; then
    echo "[1/4] 检测到 conda，检查环境 ${ENV_NAME} ..."
    # 幂等判断要验证环境"可用"而非仅目录存在：中断安装可能留下无效空壳目录
    ENV_OK=false
    if conda env list | grep -Eq "^${ENV_NAME}[[:space:]]" \
       && conda run -n "${ENV_NAME}" python --version >/dev/null 2>&1; then
        ENV_OK=true
    fi
    if [[ "${ENV_OK}" == true ]]; then
        echo "  环境已存在且可用，跳过创建（幂等）"
    elif [[ "${SKIP_CONDA_CREATE:-0}" == "1" ]]; then
        echo "  SKIP_CONDA_CREATE=1：演示模式跳过 conda 环境创建（使用系统 Python）"
    else
        # 若存在无效残留目录，先清理再重建（该目录由本脚本创建，可安全重建）
        if conda env list | grep -Eq "^${ENV_NAME}[[:space:]]"; then
            echo "  检测到无效残留环境，先清理 ..."
            conda env remove -n "${ENV_NAME}" -y || true
        fi
        conda create -y -n "${ENV_NAME}" python=3.10
        echo "  环境创建完成"
    fi
    echo "  提示：后续 start.sh 将自动激活该环境"
else
    echo "[1/4] conda 未安装（UNKNOWN：现场环境未探测到），使用系统 Python：$(python --version 2>&1)"
fi

# --- 2. CUDA / cuDNN 检测（无 GPU 自动降级 CPU）---
if command -v nvidia-smi >/dev/null 2>&1; then
    echo "[2/4] 检测到 NVIDIA 驱动："
    nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
    CUDA_VERSION="$(nvcc --version 2>/dev/null | grep -o 'release [0-9.]*' | head -1 || true)"
    echo "  CUDA 版本: ${CUDA_VERSION:-UNKNOWN（nvcc 未安装或未加入 PATH）}"
    echo "  cuDNN 版本: UNKNOWN（需现场 'conda list cudnn' 确认）"
else
    echo "[2/4] 未检测到 nvidia-smi → GPU 不可用，降级为 CPU 推理（教学演示足够）"
fi

# --- 3. pip 依赖安装（幂等：已安装则跳过）---
echo "[3/4] 检查并安装 Python 依赖 ..."
PY_BIN="$(command -v python || command -v python3)"
for pkg in "pillow>=10.0" "requests>=2.31"; do
    pkg_name="${pkg%%>=*}"
    if "${PY_BIN}" -c "import importlib.metadata as m; m.version('${pkg_name}')" >/dev/null 2>&1; then
        echo "  ${pkg_name} 已安装（$( "${PY_BIN}" -c "import importlib.metadata as m; print(m.version('${pkg_name}'))")），跳过"
    else
        "${PY_BIN}" -m pip install "${pkg}"
    fi
done
echo "  可选依赖（现场按需）：fastapi uvicorn pymongo neo4j langgraph torch vllm —— 版本 UNKNOWN（现场确认）"

# --- 4. 目录与自检（幂等）---
echo "[4/4] 初始化目录并运行自检 ..."
mkdir -p "${PROJECT_DIR}/03_测试/截图" "${PROJECT_DIR}/01_设计/流程图" "${PROJECT_DIR}/01_设计/思维导图"
"${PY_BIN}" -m unittest discover -s "${PROJECT_DIR}/03_测试" -q
echo "===== 工单01 安装完成 $(date '+%Y-%m-%d %H:%M:%S') ====="
