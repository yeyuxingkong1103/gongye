#!/usr/bin/env bash
# =============================================================================
# 工单04 启动脚本：环境激活 + 健康检查 + 后台启动 + PID 文件 + 日志重定向
# 用法：bash 05_部署/start.sh
# =============================================================================
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_ROOT="$(cd "$BASE_DIR/../.." && pwd)"
PID_FILE="$BASE_DIR/logs/app.pid"
LOG_FILE="$BASE_DIR/logs/app.log"
COMPOSE_FILE="$BASE_DIR/02_研发/docker-compose.yml"
ENV_NAME="gongdan04"
PORT=8000

mkdir -p "$BASE_DIR/logs"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

# --- 幂等：已在运行则不重复启动 ---
if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    log "服务已在运行 (PID=$(cat "$PID_FILE"))，跳过重复启动。"
    exit 0
fi

# --- 1. 环境激活 ---
if command -v conda >/dev/null 2>&1; then
    # shellcheck disable=SC1091
    eval "$(conda shell.bash hook)"
    conda activate "$ENV_NAME" 2>/dev/null || log "WARN: conda 环境 $ENV_NAME 不存在，使用系统 Python。"
fi

# --- 2. 健康检查（启动前校验配置与镜像 Tag） ---
log "启动前健康检查..."
if ! grep -q "v1.0.0-g1a2b3c4" "$COMPOSE_FILE"; then
    log "ERROR: 镜像 Tag 与版本不一致，禁止启动（须绑定 Commit SHA）。"
    exit 1
fi
if grep -qi "image:.*:latest" "$COMPOSE_FILE"; then
    log "ERROR: 生产禁止使用 latest 镜像 Tag。"
    exit 1
fi
log "健康检查通过：版本 v1.0.0-g1a2b3c4，无 latest 镜像。"

# --- 3. 启动容器编排（若 Docker 可用） ---
if command -v docker >/dev/null 2>&1; then
    log "启动 Docker Compose 编排（8 服务）..."
    docker compose -f "$COMPOSE_FILE" up -d >>"$LOG_FILE" 2>&1 || log "WARN: Compose 启动失败，进入单机 Mock 模式。"
else
    log "WARN: 未检测到 Docker，跳过容器启动（教学演示 Mock 模式）。"
fi

# --- 4. 后台启动本地演示服务并记录 PID ---
log "启动本地演示服务，监听 127.0.0.1:$PORT ..."
nohup python "$PROJECT_ROOT/run.py" >"$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
sleep 2

# --- 5. 启动后健康检查 ---
if curl -fsS "http://127.0.0.1:$PORT/" >/dev/null 2>&1 || kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    log "[完成] 启动成功，PID=$(cat "$PID_FILE")，日志：$LOG_FILE"
else
    log "ERROR: 启动后进程未存活，请查看 $LOG_FILE"
    exit 1
fi
