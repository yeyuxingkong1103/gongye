#!/usr/bin/env bash
# 工单03-0 Linux 健康检查脚本
set -uo pipefail
BASE="${BASE:-http://127.0.0.1:8010}"
for U in "/health" "/wo030/" "/eval/gate"; do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "$BASE$U" || echo 000)
  echo "$U -> $CODE"
  [ "$CODE" = "200" ] || exit 1
done
echo "全部通过"
