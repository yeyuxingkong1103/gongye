#!/usr/bin/env bash
# 恢复：需传入备份目录，执行前二次确认
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
B="${1:?用法: bash restore.sh <备份目录>}"
test -f "$B/mysql.sql" || { echo "备份缺失 mysql.sql"; exit 1; }
read -r -p "确认覆盖当前 agent 库？输入 YES 继续: " ans
[ "$ans" = "YES" ] || exit 1
docker compose -f "$D/docker-compose.yml" exec -T mysql \
  mysql -uagent -p"$MYSQL_PASSWORD" agent < "$B/mysql.sql"
echo "[WO04] 恢复完成，请执行健康检查与数据抽样核对"
