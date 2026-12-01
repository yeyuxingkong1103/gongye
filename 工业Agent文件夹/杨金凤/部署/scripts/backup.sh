#!/usr/bin/env bash
# ============================================================
# 备份：数据卷 + .env + compose 配置 + 版本信息
# 用法：bash scripts/backup.sh
# 产物：部署/backups/YYYYMMDD_HHMMSS/（含 manifest.txt）
# 说明：在线备份（数据库运行时打包），生产建议先进入维护窗口。
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
cd "$DEPLOY_DIR"

STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$DEPLOY_DIR/backups/$STAMP"
mkdir -p "$BACKUP_DIR"

# 从 compose 配置读取项目名，用于筛选属于本项目的卷
PROJECT="$(docker compose -f "$COMPOSE_FILE" config 2>/dev/null | awk '/^name:/{print $2; exit}')"
PROJECT="${PROJECT:-agent-diag}"

echo "[1/4] 记录版本信息（用于版本追溯）..."
{
  echo "backup_time=$STAMP"
  echo "compose_project=$PROJECT"
  echo "image=${AGENT_API_IMAGE:-$(grep -E '^AGENT_API_IMAGE=' "$DEPLOY_DIR/.env" 2>/dev/null | cut -d= -f2 || echo unknown)}"
  echo "commit_sha=$(git -C "$DEPLOY_DIR/.." rev-parse HEAD 2>/dev/null || echo 'not-a-git-repo')"
  echo "backup_tool=scripts/backup.sh"
} > "$BACKUP_DIR/manifest.txt"

echo "[2/4] 备份配置文件（.env 含密钥，请确保备份目录访问权限受限）..."
[[ -f "$DEPLOY_DIR/.env" ]] && cp "$DEPLOY_DIR/.env" "$BACKUP_DIR/.env.bak"
cp "$COMPOSE_FILE" "$BACKUP_DIR/docker-compose.yml.bak"
cp "$DEPLOY_DIR/nginx.conf" "$BACKUP_DIR/nginx.conf.bak"
chmod 700 "$BACKUP_DIR" 2>/dev/null || true

echo "[3/4] 备份数据卷 ..."
mapfile -t VOLUMES < <(docker volume ls -q --filter "label=com.docker.compose.project=${PROJECT}")
if [[ ${#VOLUMES[@]} -eq 0 ]]; then
  echo "  [警告] 未发现属于项目 ${PROJECT} 的数据卷，请确认服务已启动过。" >&2
fi
for vol in "${VOLUMES[@]}"; do
  echo "  打包卷：$vol"
  docker run --rm \
    -v "${vol}:/volume:ro" \
    -v "${BACKUP_DIR}:/backup" \
    busybox:1.36 sh -c "cd /volume && tar czf /backup/${vol}.tar.gz ."
  echo "$vol" >> "$BACKUP_DIR/manifest.txt"
done

echo "[4/4] 完成。"
echo "备份目录：$BACKUP_DIR"
echo "请妥善保管该目录（含 .env.bak，内含密钥），禁止上传到外部网盘或代码仓库。"
