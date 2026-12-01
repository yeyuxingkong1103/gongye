#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
RUNTIME="${WO05_RUNTIME_DIR:-$ROOT/runtime}"
[[ -d "$RUNTIME" ]] || { printf '%s\n' '服务未运行'; exit 0; }
PIDFILE="$RUNTIME/api.pid"
exec 9>"$RUNTIME/api.lock"
flock -n 9 || { printf '%s\n' '启动/停止操作进行中' >&2; exit 1; }
[[ -f "$PIDFILE" ]] || { printf '%s\n' '没有 PID 文件，不停止任何进程'; exit 0; }
read -r pid expected_start < "$PIDFILE"
[[ "$pid" =~ ^[0-9]+$ && "$expected_start" =~ ^[0-9]+$ ]] || { printf '%s\n' 'PID 文件非法，拒绝停止' >&2; exit 1; }
if ! kill -0 "$pid" 2>/dev/null; then
  rm -f -- "$PIDFILE"
  printf '%s\n' '进程已退出，已清理 PID 文件'
  exit 0
fi
matches() {
  [[ -r "/proc/$pid/stat" && -r "/proc/$pid/cmdline" ]] || return 1
  local stat cmd
  local -a fields
  stat="$(<"/proc/$pid/stat")"
  read -ra fields <<< "${stat##*) }"
  [[ "${fields[19]}" == "$expected_start" ]] || return 1
  cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline")"
  [[ "$cmd" == *'-m uvicorn wo05.api:app --host 127.0.0.1 --port 8086'* ]]
}
matches || { printf '%s\n' 'PID 身份不匹配，拒绝停止其他进程' >&2; exit 1; }
kill -TERM "$pid"
for ((i=0; i<30; i++)); do
  if ! kill -0 "$pid" 2>/dev/null || ! matches; then
    rm -f -- "$PIDFILE"
    printf '%s\n' '工单05服务已停止'
    exit 0
  fi
  sleep 1
done
printf '%s\n' '进程尚未退出，保留 PID 文件，请检查；不执行全局杀进程或强制 KILL' >&2
exit 1
