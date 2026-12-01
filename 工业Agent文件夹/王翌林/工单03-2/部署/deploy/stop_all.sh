#!/usr/bin/env bash
# 一键停止：检索 API
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
bash "$ROOT/部署/deploy/stop_api.sh"
echo "工单03-2 服务已全部停止"
