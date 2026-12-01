#!/usr/bin/env bash
# 安装 Linux + Conda 独立环境；--with-cuda 仅在有 NVIDIA GPU 时安装 CUDA Toolkit。
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_PREFIX="${IND_CONDA_PREFIX:-${ROOT_DIR}/.conda}"
WITH_CUDA=0
INSTALL_TEST_DEPS=1

# 参数只控制可选能力，不修改系统全局 Python 或隐藏安装错误。
for arg in "$@"; do
  case "${arg}" in
    --with-cuda) WITH_CUDA=1 ;;
    --without-tests) INSTALL_TEST_DEPS=0 ;;
    *) printf '未知参数：%s\n' "${arg}" >&2; exit 2 ;;
  esac
done

[[ "$(uname -s)" == "Linux" ]] || { printf '本脚本仅支持 Linux。\n' >&2; exit 1; }
command -v curl >/dev/null || { printf '请先安装 curl。\n' >&2; exit 1; }

# 无 Conda 时安装到当前用户目录，避免需要 root 和污染系统环境。
if ! command -v conda >/dev/null 2>&1; then
  mkdir -p "${SCRIPT_DIR}/runtime"
  INSTALLER="${SCRIPT_DIR}/runtime/Miniconda3-latest-Linux-x86_64.sh"
  curl --fail --location --retry 3 \
    "https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh" \
    --output "${INSTALLER}"
  bash "${INSTALLER}" -b -p "${HOME}/miniconda3"
  source "${HOME}/miniconda3/etc/profile.d/conda.sh"
else
  source "$(conda info --base)/etc/profile.d/conda.sh"
fi

# 使用固定项目前缀，删除或重装不会影响其他 Conda 环境。
if [[ ! -x "${ENV_PREFIX}/bin/python" ]]; then
  conda create --prefix "${ENV_PREFIX}" python=3.12 -y
fi
"${ENV_PREFIX}/bin/python" -m pip install --upgrade pip
if [[ "${INSTALL_TEST_DEPS}" == "1" ]]; then
  "${ENV_PREFIX}/bin/python" -m pip install -r "${ROOT_DIR}/研发/requirements.txt"
fi

# CUDA 不是当前规则诊断服务的运行依赖；仅在用户明确要求时安装。
if [[ "${WITH_CUDA}" == "1" ]]; then
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    printf '未检测到 NVIDIA 驱动，CUDA 安装标记为 NOT_RUN。\n' >&2
    exit 3
  fi
  nvidia-smi
  conda install --prefix "${ENV_PREFIX}" -c nvidia cuda-toolkit=12.4 -y
  "${ENV_PREFIX}/bin/python" -c "import ctypes; ctypes.CDLL('libcudart.so'); print('CUDA Runtime 可加载')"
else
  printf '当前安装为 CPU 模式；CUDA/vLLM 状态：NOT_RUN。\n'
fi

printf '安装完成：%s\n启动命令：bash %s/start.sh\n' "${ENV_PREFIX}" "${SCRIPT_DIR}"
