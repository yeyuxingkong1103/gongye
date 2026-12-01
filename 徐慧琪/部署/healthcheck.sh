#!/usr/bin/env bash
# 健康检查不仅验证端口，还校验 HTTP 200 和响应中的 UP 标记。
set -Eeuo pipefail

HOST="${IND_HOST:-127.0.0.1}"
# 对外监听 0.0.0.0 时，健康检查仍访问本机回环地址。
[[ "${HOST}" == "0.0.0.0" || "${HOST}" == "::" ]] && HOST="127.0.0.1"
PORT="${IND_PORT:-8000}"
URL="http://${HOST}:${PORT}/api/health"
RESPONSE="$(curl --fail --silent --show-error --max-time 3 "${URL}")"

# 使用 Python 标准库解析 JSON，避免把错误页面误判为健康。
python3 -c 'import json,sys; data=json.load(sys.stdin); assert data["status"] == "UP"; assert data["knowledge"]["cases"] > 0; print(json.dumps(data, ensure_ascii=False))' <<<"${RESPONSE}"
