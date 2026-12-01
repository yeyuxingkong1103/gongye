#!/usr/bin/env bash
# 工单03-2 Linux 结束脚本
set -uo pipefail
pkill -f "uvicorn apps.api.main:app" && echo "已停止 工单03-2 服务" || echo "未发现运行中的服务"
