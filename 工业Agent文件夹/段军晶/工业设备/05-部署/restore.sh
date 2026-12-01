#!/usr/bin/env bash
# =============================================================================
# 恢复脚本：从备份包恢复运行时数据（恢复前自动再备份一次）
# 用法：bash restore.sh /path/to/industrial-agent-YYYYmmdd-HHMMSS.tar.gz
# =============================================================================
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "用法：bash restore.sh <备份包路径>"
  exit 1
fi

ARCHIVE="$1"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_HOME="${APP_HOME:-$(cd "${SCRIPT_DIR}/.." && pwd)}"

[ -f "${ARCHIVE}" ] || { echo "备份包不存在：${ARCHIVE}"; exit 1; }

echo "停止服务..."
bash "${SCRIPT_DIR}/stop.sh" || true

echo "恢复前自动备份当前数据..."
bash "${SCRIPT_DIR}/backup.sh" >/dev/null || true

echo "解压备份到 ${APP_HOME}"
tar -xzf "${ARCHIVE}" -C "${APP_HOME}"

echo "启动服务..."
bash "${SCRIPT_DIR}/start.sh"

echo "恢复完成"
