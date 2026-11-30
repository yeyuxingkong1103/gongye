#!/usr/bin/env bash
# =============================================================================
# 服务启动脚本（Linux 生产）
# 用途：按顺序拉起 数据层 → 模型层 → 应用层 → 网关，并做健康检查
# 用法：bash start.sh [--dev]
# --dev : 开发模式，只起数据层 + 本地后端（不起 vLLM 大Model，用 MOCK LLM）
# 依赖：先执行 install.sh；已 docker compose；.env 已填（从 .env.example 复制）
# 幂等：已运行的服务 compose up 不会重复创建容器。
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")" # 始终以 部署/ 为工作目录

MODE="${1:---prod}" # 默认生产模式
COMPOSE="docker compose -f docker-compose.yml --env-file .env"
PID_DIR="$(dirname "$0")/run" # 本地 PID 文件目录（--dev 模式用）
mkdir -p "$PID_DIR"

log() { echo "[$(date +'%F %T')] $*"; }

check_env() {
  if [ ! -f .env ]; then
    log "✗ 缺少 .env，请先：cp .env.example .env 并填写密钥"; exit 1
  fi
  if ! command -v docker >/dev/null 2>&1; then
    log "✗ 未找到 docker，请先执行 install.sh"; exit 1
  fi
  log "✓ 环境检查通过（.env + docker）"
}

start_data() {
  log "[1/4] 拉起数据层（mysql/redis/milvus/neo4j/mongo）..."
  $COMPOSE up -d mysql redis milvus neo4j mongo
  log " 等待数据层健康..."
  $COMPOSE up -d --wait mysql redis milvus neo4j mongo || \
    log " ⚠ 部分数据层未就绪（继续启动，稍后 health 检查）"
}

start_models() {
  if [ "$MODE" = "--dev" ]; then
    log "[2/4] 开发模式：跳过 vLLM，使用 MOCK LLM"; return
  fi
  log "[2/4] 拉起模型层（vllm-center 72B FP8 / vllm-edge 14B）..."
  $COMPOSE up -d vllm-center vllm-edge
  log " 等待模型加载（首次加载 72B 约 3-5 分钟）..."
  sleep 30
}

start_app() {
  if [ "$MODE" = "--dev" ]; then
    # 开发模式：直接用 conda 环境起本地后端（不经容器），便于调试
    log "[3/4] 开发模式：本地启动后端 API（8123）+ 网关（8010）..."
    conda run -n industrial-agent python -m uvicorn rgr_service:app --host 0.0.0.0 --port 8123 \
      > "$PID_DIR/api.log" 2>&1 & echo $! > "$PID_DIR/api.pid"
    conda run -n industrial-agent python -m uvicorn api_gateway:app --host 0.0.0.0 --port 8010 \
      > "$PID_DIR/gateway.log" 2>&1 & echo $! > "$PID_DIR/gateway.pid"
    log " ✓ 本地后端已起（日志：$PID_DIR/）"
  else
    log "[3/4] 拉起应用后端 + 诊断 Agent（agent-diag）..."
    $COMPOSE up -d --wait agent-diag
  fi
}

start_gateway() {
  if [ "$MODE" = "--dev" ]; then
    log "[4/4] 开发模式：跳过 nginx（直连 8010/8123）"; return
  fi
  log "[4/4] 拉起 HTTPS 网关 nginx..."
  $COMPOSE up -d --wait nginx
}

health() {
  log "---- 健康检查 ----"
  local fail=0
  if [ "$MODE" != "--dev" ]; then
    for svc in vllm-center vllm-edge mysql redis milvus neo4j agent-diag nginx; do
      st=$($COMPOSE ps --format '{{.Service}} {{.Status}}' 2>/dev/null | grep "^$svc" | head -1 || true)
      case "$st" in
        *Up*) log " ✅ $svc";;
        *) log " ❌ $svc ($st)"; fail=1;;
      esac
    done
  fi
  for port in 8123 8010; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/health" || echo 000)
    [ "$code" = "200" ] && log " ✅ localhost:$port/health" || { log " ⚠ localhost:$port/health ($code)"; }
  done
  [ $fail -eq 0 ] && log "✅ 启动完成" || log "⚠ 部分服务异常，请检查日志：docker compose logs <service>"
}

main() {
  log "========== 服务启动开始（模式：$MODE）=========="
  check_env
  start_data
  start_models
  start_app
  start_gateway
  health
  log "访问地址：https://<host>（生产）/ http://<host>:8010（开发）"
}
main "$@"
