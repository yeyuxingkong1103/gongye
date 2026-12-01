#!/usr/bin/env bash
# 工单04 备份脚本：SQLite 一致性备份 + Trace/图谱/上传/配置打包 + 校验清单
# 宿主机用法：DATA_DIR=... BACKUP_DIR=... ./backup.sh
# 容器内用法：DATA_DIR=/data BACKUP_DIR=/backups ./backup.sh
set -euo pipefail
DATA_DIR="${DATA_DIR:-/data}"
BACKUP_DIR="${BACKUP_DIR:-$(cd "$(dirname "$0")" && pwd)/backups}"
STAMP="$(date +%Y%m%d_%H%M%S)"
WORK="$(mktemp -d)"
OUT="$BACKUP_DIR/agent_backup_${STAMP}.tar.gz"
mkdir -p "$BACKUP_DIR"

echo "[1/4] 备份 SQLite（使用 .backup 保证一致性）"
if [ -f "$DATA_DIR/agent.db" ]; then
  if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$DATA_DIR/agent.db" ".backup '$WORK/agent.db'"
  else
    cp "$DATA_DIR/agent.db" "$WORK/agent.db"
    echo "WARN 未安装 sqlite3，已直接复制（建议停机或低峰执行）"
  fi
fi

echo "[2/4] 打包 Trace / 图谱 / 上传"
for d in traces graph uploads; do
  [ -d "$DATA_DIR/$d" ] && cp -r "$DATA_DIR/$d" "$WORK/" || true
done

echo "[3/4] 生成清单"
{
  echo "backup_time=$(date '+%Y-%m-%d %H:%M:%S')"
  echo "host=$(hostname)"
  echo "db_sha256=$(sha256sum "$WORK/agent.db" 2>/dev/null | awk '{print $1}')"
  echo "trace_files=$(find "$WORK/traces" -type f 2>/dev/null | wc -l | tr -d ' ')"
} > "$WORK/MANIFEST.txt"

tar -czf "$OUT" -C "$WORK" .
rm -rf "$WORK"

echo "[4/4] 完成：$OUT"
# 保留最近 14 份
ls -1t "$BACKUP_DIR"/agent_backup_*.tar.gz 2>/dev/null | tail -n +15 | xargs -r rm -f
