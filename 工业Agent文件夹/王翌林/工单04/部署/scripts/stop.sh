#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common.sh"
[[ -f var/api.pid ]] || { echo '没有本地PID记录'; exit 0; }
pid=$(<var/api.pid)
[[ "$pid" =~ ^[0-9]+$ ]] || { echo '非法PID' >&2; exit 1; }
if kill -0 "$pid" 2>/dev/null; then
  cmd=$(tr '\0' ' ' <"/proc/$pid/cmdline")
  [[ "$cmd" == *"uvicorn wo04.api:app"* && "$cmd" == *"--port 8084"* && "$(readlink "/proc/$pid/cwd")" == "$ROOT" ]] || { echo 'PID不属于本项目8084服务，拒绝停止' >&2; exit 1; }
  kill "$pid"
  for _ in {1..30}; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  kill -0 "$pid" 2>/dev/null && { echo '进程仍未退出' >&2; exit 1; }
fi
rm -f var/api.pid
