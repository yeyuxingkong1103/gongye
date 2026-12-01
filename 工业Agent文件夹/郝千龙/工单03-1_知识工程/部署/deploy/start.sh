#!/usr/bin/env bash
# =============================================================================
# 启动脚本：API（uvicorn）+ 白盒工作台（Streamlit）
# 用法：bash deploy/start.sh [--with-web]
# =============================================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
ENV_NAME="${IA_ENV_NAME:-industrial-agent}"
RUN_DIR="$PROJECT_ROOT/storage/run"
LOG_DIR="$PROJECT_ROOT/logs"
mkdir -p "$RUN_DIR" "$LOG_DIR"

log() { echo -e "\033[1;32m[start]\033[0m $*"; }
fail() { echo -e "\033[1;31m[error]\033[0m $*"; exit 1; }

command -v conda >/dev/null 2>&1 || fail "未找到 conda"
eval "$(conda shell.bash hook)"
conda activate "$ENV_NAME" || fail "无法激活环境 $ENV_NAME，请先执行 deploy/install.sh"

# 加载环境变量
set -a; [[ -f .env ]] && source .env; set +a
export IA_PORT="${IA_PORT:-8000}"
export IA_WEB_PORT="${IA_WEB_PORT:-8501}"

# 索引健康检查：不存在则自动构建
if [[ ! -f storage/index/manifest.json ]]; then
  log "未发现索引，自动构建..."
  python -m src.knowledge.indexer
fi

# 避免重复启动
if [[ -f "$RUN_DIR/api.pid" ]] && kill -0 "$(cat "$RUN_DIR/api.pid")" 2>/dev/null; then
  log "API 已在运行 (pid=$(cat "$RUN_DIR/api.pid"))"
else
  log "启动 API: 0.0.0.0:$IA_PORT"
  nohup python -m uvicorn src.api.app:app --host 0.0.0.0 --port "$IA_PORT" \
    --workers 1 --log-level info >> "$LOG_DIR/api.log" 2>&1 &
  echo $! > "$RUN_DIR/api.pid"
fi

# 健康检查（最多 180s，等待模型预热）
for i in $(seq 1 90); do
  if curl -fsS "http://127.0.0.1:$IA_PORT/health" >/dev/null 2>&1; then
    log "API 健康检查通过"
    break
  fi
  sleep 2
  [[ $i -eq 90 ]] && fail "API 启动超时，请查看 logs/api.log"
done

# 可选：启动 Streamlit 白盒工作台
if [[ "${1:-}" == "--with-web" ]]; then
  if [[ -f "$RUN_DIR/web.pid" ]] && kill -0 "$(cat "$RUN_DIR/web.pid")" 2>/dev/null; then
    log "Web 已在运行 (pid=$(cat "$RUN_DIR/web.pid"))"
  else
    log "启动 Web: 0.0.0.0:$IA_WEB_PORT"
    nohup streamlit run app_mvp_debugger.py --server.port "$IA_WEB_PORT" \
      --server.address 0.0.0.0 --server.headless true >> "$LOG_DIR/web.log" 2>&1 &
    echo $! > "$RUN_DIR/web.pid"
  fi
fi

log "完成。API 文档：http://<host>:$IA_PORT/docs"
[[ "${1:-}" == "--with-web" ]] && log "白盒工作台：http://<host>:$IA_WEB_PORT"
