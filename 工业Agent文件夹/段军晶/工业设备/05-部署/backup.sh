#!/usr/bin/env bash
# =============================================================================
# 备份脚本：打包运行时数据、知识库索引、配置与评测报告
# 用法：bash backup.sh [备份目录]
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_HOME="${APP_HOME:-$(cd "${SCRIPT_DIR}/.." && pwd)}"
BACKUP_DIR="${1:-${APP_HOME}/backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${BACKUP_DIR}/industrial-agent-${STAMP}.tar.gz"

mkdir -p "${BACKUP_DIR}"
echo "开始备份：${TARGET}"

TARGETS=(
  "02-研发/data/knowledge_base"
  "02-研发/data/runtime"
  "02-研发/frontend"
)
[ -f "${APP_HOME}/.env" ] && TARGETS+=(".env")

tar -czf "${TARGET}" \
  -C "${APP_HOME}" \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='02-研发/data/runtime/logs' \
  "${TARGETS[@]}"

# 保留最近 7 份备份
ls -1t "${BACKUP_DIR}"/industrial-agent-*.tar.gz 2>/dev/null | tail -n +8 | xargs -r rm -f

echo "备份完成：$(du -h "${TARGET}" | cut -f1)  ${TARGET}"
