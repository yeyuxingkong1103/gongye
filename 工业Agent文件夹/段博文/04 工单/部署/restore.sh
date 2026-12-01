#!/usr/bin/env bash
# 工单04 恢复脚本：先停 API，解包覆盖数据目录，再启动并校验
# 用法：./restore.sh backups/agent_backup_20261127_193000.tar.gz
set -euo pipefail
cd "$(dirname "$0")"
ARCHIVE="${1:-}"
[ -f "$ARCHIVE" ] || { echo "用法：$0 <备份文件.tar.gz>"; exit 1; }

echo "[1/5] 停止 API（避免恢复过程中写库）"
docker compose stop agent-api || true

echo "[2/5] 解包到临时目录并校验"
TMP="$(mktemp -d)"
tar -xzf "$ARCHIVE" -C "$TMP"
[ -f "$TMP/MANIFEST.txt" ] && cat "$TMP/MANIFEST.txt"
if [ -f "$TMP/agent.db" ]; then
  sqlite3 "$TMP/agent.db" "PRAGMA integrity_check;" | grep -q ok || { echo "数据库完整性校验失败"; exit 1; }
fi

echo "[3/5] 覆盖数据卷（先备份当前数据）"
./backup.sh >/dev/null 2>&1 || true
docker run --rm -v industrial-agent_agent-data:/data -v "$TMP":/restore alpine:3.20 \
  sh -c "rm -rf /data/agent.db /data/traces /data/graph /data/uploads && cp -r /restore/. /data/"

echo "[4/5] 启动 API"
docker compose start agent-api

echo "[5/5] 健康检查"
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8034/health >/dev/null 2>&1; then
    echo "恢复完成"; rm -rf "$TMP"; exit 0
  fi
  sleep 3
done
echo "恢复后健康检查失败，请查看 docker compose logs agent-api"; exit 1
