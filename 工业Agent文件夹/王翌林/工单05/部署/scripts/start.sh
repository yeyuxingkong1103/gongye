#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
PYTHON="${WO05_PYTHON:-python}"
: "${WO05_ACCOUNTS:?必须配置服务端 WO05_ACCOUNTS，禁止默认密码或空账号}"
"$PYTHON" - <<'PY'
import json, os
accounts = json.loads(os.environ['WO05_ACCOUNTS'])
assert isinstance(accounts, dict) and accounts, 'WO05_ACCOUNTS must be a nonempty token -> identity object'
for token, identity in accounts.items():
    assert isinstance(token, str) and len(token) >= 32, 'use random tokens of at least 32 characters'
    assert isinstance(identity, dict) and isinstance(identity.get('id'), str) and identity['id'].strip(), 'identity.id required'
    assert identity.get('role') in {'expert', 'supervisor', 'admin'}, 'unsupported role'
PY
export PYTHONPATH="$ROOT/研发/src${PYTHONPATH:+:$PYTHONPATH}"
export WO05_RUNTIME_DIR="${WO05_RUNTIME_DIR:-$ROOT/runtime}"
mkdir -p "$WO05_RUNTIME_DIR"
PIDFILE="$WO05_RUNTIME_DIR/api.pid"
exec 9>"$WO05_RUNTIME_DIR/api.lock"
flock -n 9 || { printf '%s\n' '启动/停止操作进行中' >&2; exit 1; }
if [[ -f "$PIDFILE" ]]; then
  read -r old_pid old_start < "$PIDFILE"
  if [[ "$old_pid" =~ ^[0-9]+$ ]] && kill -0 "$old_pid" 2>/dev/null; then
    printf '%s\n' 'PID 文件对应进程仍存在，请先执行 stop.sh；不覆盖 PID 文件' >&2
    exit 1
  fi
  rm -f -- "$PIDFILE"
fi
"$PYTHON" - <<'PY'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1', 8086))
PY
nohup "$PYTHON" -m uvicorn wo05.api:app --host 127.0.0.1 --port 8086 >"$WO05_RUNTIME_DIR/api.log" 2>&1 9>&- &
pid=$!
if [[ ! -r "/proc/$pid/stat" ]]; then
  printf '%s\n' '服务未启动，检查 runtime/api.log' >&2
  exit 1
fi
stat="$(<"/proc/$pid/stat")"
read -ra fields <<< "${stat##*) }"
printf '%s %s\n' "$pid" "${fields[19]}" > "$PIDFILE"
for ((i=0; i<30; i++)); do
  if ! kill -0 "$pid" 2>/dev/null; then
    rm -f -- "$PIDFILE"
    printf '%s\n' '服务启动失败，检查 runtime/api.log' >&2
    exit 1
  fi
  if "$PYTHON" - <<'PY' 2>/dev/null
import json, urllib.request
with urllib.request.urlopen('http://127.0.0.1:8086/health', timeout=1) as response:
    assert json.load(response)['status'] == 'ok'
PY
  then
    printf '工单05已启动 PID=%s URL=http://127.0.0.1:8086（非生产验收）\n' "$pid"
    exit 0
  fi
  sleep 1
done
printf '%s\n' '健康检查超时，保留 PID 以便 stop.sh 安全停止；检查 api.log' >&2
exit 1
