#!/usr/bin/env bash
# =============================================================================
# 工业设备故障智能诊断与工单管理 Agent - 安装脚本（Linux）
# -----------------------------------------------------------------------------
# 功能：
#   1. 创建/复用 conda 环境（Python 3.12）
#   2. 检测 GPU 并安装 CUDA 运行时（可用 --cpu 跳过）
#   3. 安装 Python 依赖
#   4. 初始化运行时目录与 .env
#   5. 校验知识库与健康检查
#
# 用法：
#   sudo bash install.sh                     # 默认安装到 /opt/industrial-agent
#   sudo INSTALL_ROOT=/data/industrial-agent bash install.sh
#   sudo bash install.sh --cpu               # 无 GPU 环境
#   INSTALL_ROOT=/mnt/d/industrial-agent bash install.sh --cpu   # WSL 挂载 D 盘
# =============================================================================
set -euo pipefail

# ------------------------------ 可配置参数 ----------------------------------
INSTALL_ROOT="${INSTALL_ROOT:-/opt/industrial-agent}"
CONDA_ROOT="${CONDA_ROOT:-/opt/conda}"
ENV_NAME="${ENV_NAME:-industrial-agent}"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
CUDA_VERSION="${CUDA_VERSION:-12.1}"
USE_GPU=1
WITH_PLAYWRIGHT=0

for arg in "$@"; do
  case "$arg" in
    --cpu) USE_GPU=0 ;;
    --with-playwright) WITH_PLAYWRIGHT=1 ;;
    *) echo "未知参数：$arg"; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "=============================================================="
echo " 工业 Agent 安装"
echo " 仓库目录 : ${REPO_ROOT}"
echo " 安装目录 : ${INSTALL_ROOT}"
echo " Conda    : ${CONDA_ROOT} / 环境 ${ENV_NAME}"
echo " GPU      : $([ "${USE_GPU}" = "1" ] && echo 启用 || echo 跳过)"
echo "=============================================================="

# ------------------------------ 1. 基础检查 ---------------------------------
command -v curl >/dev/null 2>&1 || { echo "缺少 curl，请先安装"; exit 1; }

# 若安装目录不是仓库目录，则复制项目（保留 data 与 .env）
if [ "${REPO_ROOT}" != "${INSTALL_ROOT}" ]; then
  echo "[1/6] 复制项目到 ${INSTALL_ROOT}"
  mkdir -p "${INSTALL_ROOT}"
  tar -C "${REPO_ROOT}" \
      --exclude='02-研发/data/runtime' \
      --exclude='__pycache__' --exclude='*.pyc' \
      -cf - . | tar -C "${INSTALL_ROOT}" -xf -
else
  echo "[1/6] 使用仓库目录作为安装目录"
fi

# ------------------------------ 2. Conda 环境 -------------------------------
if [ ! -x "${CONDA_ROOT}/bin/conda" ]; then
  echo "[2/6] 未检测到 conda，安装 Miniconda 到 ${CONDA_ROOT}"
  CONDA_INSTALLER="/tmp/miniconda.sh"
  curl -fsSL -o "${CONDA_INSTALLER}" \
    "https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh"
  bash "${CONDA_INSTALLER}" -b -p "${CONDA_ROOT}"
  rm -f "${CONDA_INSTALLER}"
else
  echo "[2/6] 已检测到 conda：${CONDA_ROOT}"
fi

# shellcheck disable=SC1091
source "${CONDA_ROOT}/etc/profile.d/conda.sh"

if conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}"; then
  echo "      conda 环境 ${ENV_NAME} 已存在，复用"
else
  echo "      创建 conda 环境 ${ENV_NAME} (Python ${PYTHON_VERSION})"
  conda create -y -n "${ENV_NAME}" "python=${PYTHON_VERSION}" pip
fi
conda activate "${ENV_NAME}"

# ------------------------------ 3. CUDA -------------------------------------
if [ "${USE_GPU}" = "1" ]; then
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    echo "[3/6] 检测到 NVIDIA GPU："
    nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || true
    echo "      安装 CUDA ${CUDA_VERSION} 运行时（conda 包，避免污染系统）"
    conda install -y -c nvidia "cuda-toolkit=${CUDA_VERSION}" || \
      echo "      CUDA toolkit 安装失败，可稍后手动安装；不影响离线规则模式"
  else
    echo "[3/6] 未检测到可用 GPU，跳过 CUDA（可用 --cpu 显式跳过）"
  fi
else
  echo "[3/6] 按参数跳过 CUDA"
fi

# ------------------------------ 4. Python 依赖 ------------------------------
echo "[4/6] 安装 Python 依赖"
python -m pip install --upgrade pip
python -m pip install -r "${INSTALL_ROOT}/requirements.txt"
if [ "${WITH_PLAYWRIGHT}" = "1" ]; then
  python -m pip install playwright==1.49.1
  python -m playwright install chromium
fi

# ------------------------------ 5. 初始化 -----------------------------------
echo "[5/6] 初始化目录与配置"
mkdir -p "${INSTALL_ROOT}/02-研发/data/runtime" \
         "${INSTALL_ROOT}/02-研发/data/runtime/logs" \
         "${INSTALL_ROOT}/05-部署/run"
if [ ! -f "${INSTALL_ROOT}/.env" ] && [ -f "${INSTALL_ROOT}/.env.example" ]; then
  cp "${INSTALL_ROOT}/.env.example" "${INSTALL_ROOT}/.env"
  echo "      已生成 .env，请按需修改 LLM/SCADA/ERP/EAM 配置"
fi

# ------------------------------ 6. 自检 -------------------------------------
echo "[6/6] 知识库自检（首次构建索引约 10~30 秒）"
cd "${INSTALL_ROOT}/02-研发"
PYTHONPATH="${INSTALL_ROOT}/02-研发" python - <<'PY'
from app.knowledge.knowledge_base import KnowledgeBase
kb = KnowledgeBase.get()
meta = kb.ensure_ready()
print("知识库就绪：文档", len(kb.documents), "案例", len(kb.cases),
      "备件", len(kb.spares), "图谱节点", kb.graph.stats()["node_count"])
PY

echo "=============================================================="
echo " 安装完成"
echo " 启动：bash ${INSTALL_ROOT}/05-部署/start.sh"
echo " 停止：bash ${INSTALL_ROOT}/05-部署/stop.sh"
echo " 访问：http://<服务器IP>:8010"
echo "=============================================================="
