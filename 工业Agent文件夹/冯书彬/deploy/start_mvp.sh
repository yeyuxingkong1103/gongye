#!/usr/bin/env bash
# 工单02 MVP 白盒调试台启动脚本（幂等、带日志、Windows Git Bash 兼容）
# 用法：bash deploy/start_mvp.sh
# 说明：优先使用当前 Python 环境的 streamlit；未安装则提示静态镜像路径

set -uo pipefail
BASE="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$BASE/deploy/logs/start_mvp.log"
APP="$BASE/coding/app_mvp_debugger.py"
mkdir -p "$BASE/deploy/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== 启动 MVP 白盒调试台 ==="
# 幂等检查：Git Bash 无 pgrep，用 ps + grep 代替
if ps -ef 2>/dev/null | grep -i "[a]pp_mvp_debugger" | grep -q "streamlit"; then
  log "已在运行，跳过重复启动（幂等）"
  exit 0
fi
# 以当前 Python 能否真实导入 streamlit 为准（不用 command -v，避免跨环境 shim 误判）
if python -c "import streamlit" >/dev/null 2>&1; then
  nohup python -m streamlit run "$APP" --server.port 8501 >>"$LOG" 2>&1 &
  log "streamlit 已启动，访问 http://localhost:8501"
else
  log "当前 Python 未安装 streamlit；可执行 pip install streamlit 后重试"
  log "或使用静态镜像：$BASE/test/screenshots/html/13-MVP白盒调试工作台.html"
fi
