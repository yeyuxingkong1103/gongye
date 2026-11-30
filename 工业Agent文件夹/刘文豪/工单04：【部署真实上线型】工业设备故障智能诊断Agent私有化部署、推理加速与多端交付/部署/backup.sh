#!/usr/bin/env bash
# 工单8 数据备份脚本
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEST="${1:-${PROJECT_ROOT}/backups}"
mkdir -p "${DEST}"
NAME="farmind_backup_$(date +%Y%m%d_%H%M%S).tar.gz"
tar -czf "${DEST}/${NAME}" -C "${PROJECT_ROOT}" data outputs 2>/dev/null || \
  tar -czf "${DEST}/${NAME}" -C "${PROJECT_ROOT}" data
echo "[backup] 完成: ${DEST}/${NAME}"
