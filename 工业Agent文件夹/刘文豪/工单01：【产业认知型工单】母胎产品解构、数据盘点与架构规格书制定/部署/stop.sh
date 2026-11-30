#!/usr/bin/env bash
# 工单01 停止脚本：本工单无长驻进程，仅做提示
set -euo pipefail
echo "[stop] 工单01 为规格/自检类工单，无常驻服务需要停止。"
echo "[stop] 如需停止后续服务，请进入对应工单目录执行其 stop.sh。"
