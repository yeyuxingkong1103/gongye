#!/usr/bin/env bash
# 按 PID 停止本应用：先 SIGTERM 优雅退出，超时后才使用 SIGKILL。
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="${SCRIPT_DIR}/runtime/app.pid"

if [[ ! -f "${PID_FILE}" ]]; then
  printf 'PID 文件不存在，服务未通过 start.sh 启动或已经停止。\n'
  exit 0
fi
PID="$(cat "${PID_FILE}")"
[[ "${PID}" =~ ^[0-9]+$ ]] || { printf 'PID 文件内容非法。\n' >&2; exit 1; }

if ! kill -0 "${PID}" 2>/dev/null; then
  rm -f "${PID_FILE}"
  printf '进程 %s 已不存在，PID 文件已清理。\n' "${PID}"
  exit 0
fi

# 核对命令行，避免 PID 重用后误杀无关进程。
if ! tr '\0' ' ' < "/proc/${PID}/cmdline" 2>/dev/null | grep -F '研发/run.py' >/dev/null; then
  printf 'PID %s 不属于本应用，拒绝停止。\n' "${PID}" >&2
  exit 1
fi

kill -TERM "${PID}"
for attempt in $(seq 1 20); do
  if ! kill -0 "${PID}" 2>/dev/null; then
    rm -f "${PID_FILE}"
    printf '服务已优雅停止，PID=%s\n' "${PID}"
    exit 0
  fi
  sleep 0.5
done

printf '优雅停止超时，强制结束 PID=%s\n' "${PID}" >&2
kill -KILL "${PID}"
rm -f "${PID_FILE}"
