#!/usr/bin/env bash
# ============================================================
# 一键停止：停止 API 及压测/评测等关联进程
# 用法：bash 部署/stop_all.sh
# ============================================================
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

bash 部署/stop_api.sh

# 兜底：清理本目录残留的 uvicorn / 压测进程
pkill -f "uvicorn wo033.api.server:app" 2>/dev/null || true
pkill -f "优化/scripts/perf_test.py" 2>/dev/null || true
echo "已停止全部服务"
