#!/usr/bin/env bash
# 备份：MySQL 逻辑备份 + 配置/密钥清单（密钥仅记文件名不落明文）
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
B="$D/backups/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$B"
docker compose -f "$D/docker-compose.yml" exec -T mysql \
  mysqldump -uagent -p"$MYSQL_PASSWORD" agent > "$B/mysql.sql"
cp "$D/docker-compose.yml" "$B/"
echo "备份目录：$B（密钥文件不复制，恢复时需重新注入）"
