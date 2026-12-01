#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common.sh"
[[ -x "$PYTHON" ]] || { echo '先运行bash 部署/scripts/install.sh' >&2; exit 1; }
[[ ! -e var/api.pid ]] || { echo 'PID文件已存在，请先health/stop核验' >&2; exit 1; }
"$PYTHON" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",8084)); s.close()'
nohup "$PYTHON" -m uvicorn wo04.api:app --host 0.0.0.0 --port 8084 >var/api.log 2>&1 &
pid=$!
printf '%s\n' "$pid" >var/api.pid
for _ in {1..30}; do
  if bash 部署/scripts/health.sh >/dev/null 2>&1; then echo "API已启动，PID=$pid，端口8084"; exit 0; fi
  kill -0 "$pid" 2>/dev/null || { rm -f var/api.pid; echo '启动失败，请检查var/api.log' >&2; exit 1; }
  sleep 1
done
kill "$pid" 2>/dev/null || true
rm -f var/api.pid
echo '健康检查超时，已停止本次启动进程' >&2
exit 1
