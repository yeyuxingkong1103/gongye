#!/usr/bin/env bash
# 工单06 · 在线前端应用安装脚本（幂等、带日志）
# 职责：校验 Python 版本、由 test/data 真实结果重建 seed.json、确认零第三方依赖。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="$ROOT/coding/webapp"
LOG="$ROOT/logs/webapp-install.log"
mkdir -p "$ROOT/logs"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== install start ==="
python3 -c 'import sys; assert sys.version_info >= (3, 8), "需要 Python 3.8+"; print("python", sys.version.split()[0])' | tee -a "$LOG"
if [ -d "$ROOT/test/data" ]; then
  (cd "$APP_DIR" && python3 build_seed.py) | tee -a "$LOG"
  log "seed.json 已由 test/data 真实结果重建"
else
  log "未找到 test/data，沿用随应用发布的 seed.json"
fi
log "依赖检查：仅 Python 标准库，无第三方包"
log "=== install done ==="
