#!/usr/bin/env bash
# 工单04 部署 · 结束脚本：停止并移除全部容器（保留数据卷）
set -euo pipefail
cd "$(dirname "$0")"

echo "[stop] 停止全部服务 ..."
docker compose down --remove-orphans

echo "[stop] 当前容器状态："
docker compose ps || true
echo "[stop] 已完成（数据卷保留，可用 start.sh 重新拉起）"
