#!/usr/bin/env bash
# ============================================================
# 恢复：从指定备份目录还原数据卷与配置（危险操作，需二次确认）
# 用法：
#   bash scripts/restore.sh                 # 使用最新备份
#   bash scripts/restore.sh backups/20261128_103000
# 流程：确认 -> 停止服务 -> 还原卷 -> 还原配置 -> 启动 -> 健康检查
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
cd "$DEPLOY_DIR"

BACKUP_DIR="${1:-}"
if [[ -z "$BACKUP_DIR" ]]; then
  BACKUP_DIR="$(ls -1dt "$DEPLOY_DIR"/backups/*/ 2>/dev/null | head -1 || true)"
fi
if [[ -z "$BACKUP_DIR" || ! -d "$BACKUP_DIR" ]]; then
  echo "未找到可用备份目录，请指定：bash scripts/restore.sh backups/<时间戳>" >&2
  exit 1
fi
BACKUP_DIR="${BACKUP_DIR%/}"

echo "==================== 待恢复备份 ===================="
cat "$BACKUP_DIR/manifest.txt" 2>/dev/null || echo "（无 manifest.txt）"
echo "备份目录：$BACKUP_DIR"
echo "===================================================="
echo "[危险] 恢复将覆盖当前数据卷与 .env，且当前数据会被丢弃！" >&2
read -r -p "确认恢复请输入 YES：" reply
if [[ "$reply" != "YES" ]]; then
  echo "已取消。" >&2
  exit 1
fi

echo "[1/5] 停止所有服务 ..."
docker compose -f "$COMPOSE_FILE" down --remove-orphans

echo "[2/5] 还原数据卷 ..."
for archive in "$BACKUP_DIR"/*.tar.gz; do
  [[ -e "$archive" ]] || { echo "  备份中无卷归档，跳过。"; break; }
  vol="$(basename "$archive" .tar.gz)"
  echo "  还原卷：$vol"
  docker volume create "$vol" >/dev/null
  docker run --rm \
    -v "${vol}:/volume" \
    -v "${BACKUP_DIR}:/backup:ro" \
    busybox:1.36 sh -c "cd /volume && tar xzf /backup/${vol}.tar.gz"
done

echo "[3/5] 还原配置（.env / compose / nginx）..."
[[ -f "$BACKUP_DIR/.env.bak" ]] && cp "$BACKUP_DIR/.env.bak" "$DEPLOY_DIR/.env"
[[ -f "$BACKUP_DIR/docker-compose.yml.bak" ]] && cp "$BACKUP_DIR/docker-compose.yml.bak" "$COMPOSE_FILE"
[[ -f "$BACKUP_DIR/nginx.conf.bak" ]] && cp "$BACKUP_DIR/nginx.conf.bak" "$DEPLOY_DIR/nginx.conf"

echo "[4/5] 重新启动 ..."
docker compose -f "$COMPOSE_FILE" up -d

echo "[5/5] 等待健康 ..."
bash "$SCRIPT_DIR/healthcheck.sh"

echo "恢复完成。请立即人工校验业务数据一致性，并记录到运维日志。"
