#!/usr/bin/env bash
# 工单02 Linux 结束脚本
set -uo pipefail
pkill -f "uvicorn apps.api.main:app" && echo "已停止 工单02 服务" || echo "未发现运行中的服务"
