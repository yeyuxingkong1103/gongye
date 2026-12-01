#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common.sh"
"$PYTHON" -c 'import json,urllib.request; r=urllib.request.urlopen("http://127.0.0.1:8084/health",timeout=5); print(json.dumps({"http_status":r.status,"body":r.read().decode()},ensure_ascii=False))'
