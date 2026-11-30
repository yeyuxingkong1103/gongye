#!/usr/bin/env bash
# ============================================================
# 工单02 停止脚本：优雅关闭 FastAPI / Streamlit
# 用法：bash stop.sh
# ============================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUN_DIR="${PROJECT_ROOT}/.run"

stop_one() {
  local name="$1" pidfile="${RUN_DIR}/$1.pid"
  if [ -f "${pidfile}" ]; then
    local pid
    pid="$(cat "${pidfile}")"
    if kill -0 "${pid}" 2>/dev/null; then
      echo "[stop] 停止 ${name} (pid=${pid})"
      kill -TERM "${pid}" 2>/dev/null || true
      for _ in $(seq 1 10); do
        kill -0 "${pid}" 2>/dev/null || break
        sleep 1
      done
      if kill -0 "${pid}" 2>/dev/null; then
        echo "[stop] ${name} 未退出，强制 kill"
        kill -KILL "${pid}" 2>/dev/null || true
      fi
    else
      echo "[stop] ${name} 已停止"
    fi
    rm -f "${pidfile}"
  else
    echo "[stop] 未找到 ${name} 的 pid 文件，跳过"
  fi
}

stop_one "api_mvp"
stop_one "streamlit"
echo "[stop] 全部服务已停止"
