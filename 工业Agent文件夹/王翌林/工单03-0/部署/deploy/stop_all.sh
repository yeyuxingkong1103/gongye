#!/usr/bin/env bash
# 停止 API / Streamlit
set -uo pipefail
cd "$(dirname "$0")/../.."
for name in api ui; do
  pidfile="logs/${name}.pid"
  if [[ -f "$pidfile" ]]; then
    pid=$(cat "$pidfile")
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" && echo "已停止 ${name} (pid=$pid)"
    else
      echo "${name} 进程不存在"
    fi
    rm -f "$pidfile"
  fi
done
