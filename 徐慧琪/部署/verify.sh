#!/usr/bin/env bash
# 部署后验证：Shell 静态语法、健康接口、Pytest 和真实检索基准。
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_PREFIX="${IND_CONDA_PREFIX:-${ROOT_DIR}/.conda}"
PYTHON="${ENV_PREFIX}/bin/python"
[[ -x "${PYTHON}" ]] || PYTHON="$(command -v python3)"

bash -n "${SCRIPT_DIR}/install.sh" "${SCRIPT_DIR}/start.sh" "${SCRIPT_DIR}/stop.sh" "${SCRIPT_DIR}/healthcheck.sh"
bash "${SCRIPT_DIR}/healthcheck.sh"
cd "${ROOT_DIR}"
"${PYTHON}" -m pytest 测试/unit 测试/integration -q
"${PYTHON}" 优化/benchmark.py --rounds 3
printf '部署验证完成。SCADA/ERP/EAM/CUDA 实盘项仍以 NOT_RUN 为准。\n'
