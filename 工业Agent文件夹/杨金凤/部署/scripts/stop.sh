#!/usr/bin/env bash
# ============================================================
# 一键停止：默认只停容器、保留数据卷
# 用法：
#   bash scripts/stop.sh               # 停止，保留数据
#   bash scripts/stop.sh --volumes     # 停止并删除数据卷（危险，需二次确认）
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
cd "$DEPLOY_DIR"

if [[ "${1:-}" == "--volumes" ]]; then
  echo "[危险] 该操作将删除所有数据卷（数据库、向量库、图谱缓存将永久丢失）！" >&2
  echo "请先确认已完成备份：bash scripts/backup.sh" >&2
  read -r -p "确认删除数据卷请输入 YES：" reply
  if [[ "$reply" != "YES" ]]; then
    echo "已取消。" >&2
    exit 1
  fi
  echo "停止服务并删除数据卷 ..."
  docker compose -f "$COMPOSE_FILE" down --volumes --remove-orphans
else
  echo "停止服务（保留数据卷）..."
  docker compose -f "$COMPOSE_FILE" down --remove-orphans
fi

echo "已停止。检查状态：docker compose -f '$COMPOSE_FILE' ps -a"
