#!/usr/bin/env bash
# =============================================================================
# 工单05 启动脚本：环境激活 + 端口检查 + 后台启动 + PID 文件 + 日志重定向
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV="$ROOT/02_研发"
LOG_DIR="$ROOT/05_部署/logs"
PID_FILE="$LOG_DIR/eval_api.pid"
LOG_FILE="$LOG_DIR/eval_api.log"
PORT="${EVAL_API_PORT:-8055}"

mkdir -p "$LOG_DIR"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

# ---------- 1. 幂等检查 ----------
if [ -f "$PID_FILE" ]; then
    OLD_PID="$(cat "$PID_FILE")"
    if kill -0 "$OLD_PID" 2>/dev/null; then
        log "服务已在运行，PID=$OLD_PID，跳过启动"
        exit 0
    fi
    log "发现过期 PID 文件，清理"
    rm -f "$PID_FILE"
fi

# ---------- 2. 环境激活 ----------
if command -v conda >/dev/null 2>&1; then
    eval "$(conda shell.bash hook 2>/dev/null || true)"
    conda activate gd05 2>/dev/null || log "conda 环境 gd05 不可用，使用系统 Python"
fi

# ---------- 3. 端口健康检查 ----------
if python - "$PORT" <<'PY'
import socket, sys
s = socket.socket()
try:
    s.connect(("127.0.0.1", int(sys.argv[1])))
    sys.exit(1)  # 端口已被占用
except OSError:
    sys.exit(0)  # 端口可用
finally:
    s.close()
PY
then
    log "端口 $PORT 可用"
else
    log "端口 $PORT 已被占用，启动中止"
    exit 1
fi

# ---------- 4. 后台启动 ----------
log "启动评测 API 服务 (port=$PORT)"
nohup python "$DEV/eval_api.py" --host 127.0.0.1 --port "$PORT" \
    >> "$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"
log "PID=$PID 已写入 $PID_FILE"

# ---------- 5. 启动后健康检查（最多约10秒） ----------
for i in 1 2 3 4 5 6 7 8 9 10; do
    if curl -sf "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
        log "健康检查通过: http://127.0.0.1:${PORT}/health"
        exit 0
    fi
    sleep 1
done
log "健康检查未通过，请查看日志: $LOG_FILE"
exit 1
