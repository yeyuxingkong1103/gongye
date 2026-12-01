#!/usr/bin/env bash
# 工单06 · 启动 Web 应用（幂等、带日志）
# 服务由 server.py 读取 PORT 并绑定 0.0.0.0；重复执行不会重复监听。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="$ROOT/coding/webapp"
LOG="$ROOT/logs/webapp.log"
PID_FILE="$ROOT/logs/webapp.pid"
PORT="${PORT:-8899}"
PYTHON="${PYTHON:-python3}"
DATA_DIR="${APP_DATA_DIR:-$APP_DIR/data}"
BACKUP_DIR="${APP_BACKUP_DIR:-$ROOT/deploy/backups/webapp}"
mkdir -p "$ROOT/logs" "$BACKUP_DIR"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== start request port=$PORT ==="
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  log "already running pid=$(cat "$PID_FILE")，跳过启动（幂等）"
  exit 0
fi
cd "$APP_DIR"
# B4：启动前对既有库做一次幂等热备；备份失败只告警，绝不阻断服务启动。
if [ -f "$DATA_DIR/app.db" ]; then
  (APP_BACKUP_DIR="$BACKUP_DIR" APP_DATA_DIR="$DATA_DIR" \
    "$PYTHON" data_backup.py backup) >> "$LOG" 2>&1 \
    && log "启动前热备完成（幂等）" \
    || log "WARN 启动前热备失败，不阻断启动（详见日志）"
else
  log "检测到新数据目录，将由 seed.json 初始化（B4 迁移需随后执行 import）"
fi
# B5：鉴权传输 profile 可选覆盖。零配置时数组为空、不传任何 APP_AUTH_*，
# 服务端回退 platform 预设（与线上 v1.2.5 逐字等价）；迁自有域名时按需注入。
AUTH_ARGS=()
for _v in APP_AUTH_PROFILE APP_SHARE_PARAM APP_SESSION_HEADER \
          APP_TOKEN_SCHEME APP_SESSION_FALLBACK APP_CORS_ALLOW_HEADERS \
          APP_AUTH_HINT; do
  if [ -n "${!_v:-}" ]; then AUTH_ARGS+=("$_v=${!_v}"); fi
done
[ "${#AUTH_ARGS[@]}" -gt 0 ] && log "B5 auth profile args: ${AUTH_ARGS[*]}"

# B6：密钥注入（*_FILE / 环境变量）与日志目录外置。零配置时数组为空，
# 行为与 v1.2.5 一致。安全约束：只把「变量名」写日志，绝不记录口令值。
B6_ARGS=()
for _v in APP_LOG_DIR BOOTSTRAP_ADMIN_PASSWORD \
          BOOTSTRAP_ADMIN_PASSWORD_FILE BOOTSTRAP_ADMIN_USERNAME \
          APP_DEBUG_ENDPOINT; do
  if [ -n "${!_v:-}" ]; then B6_ARGS+=("$_v=${!_v}"); fi
done
[ "${#B6_ARGS[@]}" -gt 0 ] && log "B6 env keys injected: $(for _a in "${B6_ARGS[@]}"; do echo -n "${_a%%=*} "; done)(values not logged)"

env PORT="$PORT" APP_DATA_DIR="$DATA_DIR" APP_BACKUP_DIR="$BACKUP_DIR" \
  "${AUTH_ARGS[@]}" "${B6_ARGS[@]}" nohup "$PYTHON" server.py >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"
log "started pid=$(cat "$PID_FILE") port=$PORT log=$LOG"
