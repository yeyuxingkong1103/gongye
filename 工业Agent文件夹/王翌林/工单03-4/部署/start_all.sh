#!/usr/bin/env bash
# 启动 03-4 API 服务（后台），并做健康检查
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ -f 部署/.env ]; then
  set -a
  # shellcheck disable=SC1091
  . 部署/.env
  set +a
fi
HOST="${WO034_API_HOST:-127.0.0.1}"
PORT="${WO034_API_PORT:-8034}"
PY="${PYTHON_BIN:-python3}"
mkdir -p data/logs data/store data/knowledge

if [ -f data/logs/api.pid ] && kill -0 "$(cat data/logs/api.pid)" 2>/dev/null; then
  echo "服务已运行，PID=$(cat data/logs/api.pid)"
  exit 0
fi

echo "==> 启动 wo034-api on ${HOST}:${PORT}"
nohup env PYTHONPATH=研发/src "$PY" -m uvicorn wo034.api.server:app \
  --host "$HOST" --port "$PORT" --log-level info \
  > data/logs/api.log 2>&1 &
echo $! > data/logs/api.pid

for _ in $(seq 1 40); do
  if "$PY" - "$HOST" "$PORT" <<'PY' >/dev/null 2>&1
import json, sys, urllib.request
host, port = sys.argv[1], sys.argv[2]
with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=2) as resp:
    assert json.loads(resp.read())["code"] == 0
PY
  then
    echo "==> 启动成功：http://${HOST}:${PORT}/health"
    echo "    Swagger: http://${HOST}:${PORT}/docs"
    echo "    日志: data/logs/api.log"
    exit 0
  fi
  sleep 0.5
done

echo "启动失败，最近日志："
tail -30 data/logs/api.log
exit 1
