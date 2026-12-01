#!/usr/bin/env bash
# 一键启动：检索 API（默认 graphrag 配置）
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
bash 部署/deploy/start_api.sh
