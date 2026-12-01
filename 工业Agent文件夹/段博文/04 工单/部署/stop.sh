#!/usr/bin/env bash
# 工单04 停止脚本：默认保留数据卷；--volumes 可连同数据一起清理（谨慎）
set -euo pipefail
cd "$(dirname "$0")"

if [ "${1:-}" = "--volumes" ]; then
  echo "停止并删除数据卷（不可恢复，除非已有备份）"
  docker compose down --volumes --remove-orphans
else
  docker compose down --remove-orphans
  echo "已停止，数据卷保留"
fi
