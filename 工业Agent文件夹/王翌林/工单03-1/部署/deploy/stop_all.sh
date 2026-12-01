#!/usr/bin/env bash
# 结束脚本：停止 API 并清理临时 PID
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
bash "${ROOT}/部署/deploy/stop_api.sh"
echo "工单03-1 服务已全部停止"
