#!/usr/bin/env bash
# ============================================================
# 一键启动：环境检查 → 启动 API → 打印关键入口
# 用法：bash 部署/start_all.sh
# ============================================================
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "==> 检查依赖"
if ! python3 -c "import fastapi, uvicorn, langgraph" >/dev/null 2>&1; then
  echo "依赖缺失，请先执行：bash 部署/install_env.sh"
  exit 1
fi

bash 部署/start_api.sh
PORT="${WO033_API_PORT:-8033}"
echo ""
echo "服务入口："
echo "  健康检查  http://127.0.0.1:$PORT/health"
echo "  接口文档  http://127.0.0.1:$PORT/docs"
echo "  诊断接口  POST http://127.0.0.1:$PORT/api/v1/diagnose"
echo "  运行指标  http://127.0.0.1:$PORT/api/v1/metrics"
echo "  评测汇总  http://127.0.0.1:$PORT/api/v1/eval/summary"
echo "  日志      $ROOT/data/logs/api.log"
