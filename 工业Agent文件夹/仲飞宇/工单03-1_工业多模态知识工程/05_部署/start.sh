#!/usr/bin/env bash
# =============================================================================
# 工单03-1 启动脚本：环境激活 + 健康检查 + 后台启动 + PID文件 + 日志重定向
# 演示服务为标准库静态服务，承载接口契约与研发产物；生产替换为 FastAPI 服务。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DEV_DIR="$WORK_DIR/02_研发"
LOG_DIR="$WORK_DIR/05_部署/logs"
PID_FILE="$LOG_DIR/server.pid"
SERVER_LOG="$LOG_DIR/server.log"
PORT="${PORT:-8000}"
ENV_NAME="gongdan03-1"

mkdir -p "$LOG_DIR"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$SERVER_LOG"; }

# ---------- 已运行检查（幂等） ----------
if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    log "服务已在运行，PID=$(cat "$PID_FILE")，跳过重复启动。"
    exit 0
fi

# ---------- 环境激活 ----------
if command -v conda >/dev/null 2>&1 && conda env list | grep -q "^${ENV_NAME}[[:space:]]"; then
    log "激活 conda 环境 $ENV_NAME。"
    PY_RUN="conda run -n $ENV_NAME python"
else
    log "使用系统 Python。"
    PY_RUN="python"
fi

# ---------- 健康检查（启动前端口探测） ----------
if curl -fsS "http://127.0.0.1:${PORT}/README.md" >/dev/null 2>&1; then
    log "端口 $PORT 已被其他服务占用，请修改 PORT 环境变量后重试。"
    exit 1
fi

# ---------- 后台启动 ----------
log "启动演示服务：http://127.0.0.1:${PORT}/（目录 $DEV_DIR）"
nohup $PY_RUN -m http.server "$PORT" --bind 127.0.0.1 --directory "$DEV_DIR" \
    >>"$SERVER_LOG" 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"
log "服务已后台启动，PID=$PID，PID文件=$PID_FILE"

# ---------- 启动后健康检查 ----------
for _ in 1 2 3 4 5; do
    if curl -fsS "http://127.0.0.1:${PORT}/README.md" >/dev/null 2>&1; then
        log "健康检查通过：GET /README.md -> 200"
        exit 0
    fi
    sleep 1
done
log "警告：健康检查未通过，请查看 $SERVER_LOG。"
exit 1
