#!/usr/bin/env bash
# 工单04 部署 · 健康检查脚本：检查容器与关键 HTTP 接口
set -uo pipefail
cd "$(dirname "$0")"

BASE="${BASE:-http://127.0.0.1:8010}"
FAIL=0

check_http() {
  local name="$1" url="$2"
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "$url" || echo "000")
  if [ "$code" = "200" ]; then
    echo "[OK]   $name -> $url ($code)"
  else
    echo "[FAIL] $name -> $url ($code)"
    FAIL=$((FAIL + 1))
  fi
}

echo "===== 容器状态 ====="
docker compose ps || true

echo "===== HTTP 接口 ====="
check_http "健康检查" "$BASE/health"
check_http "质量门禁" "$BASE/eval/gate"
check_http "前端页面" "$BASE/app/"
check_http "接口文档" "$BASE/docs"

if [ "$FAIL" -gt 0 ]; then
  echo "存在 $FAIL 项异常，请查看容器日志：docker compose logs --tail=200"
  exit 1
fi
echo "全部健康检查通过"
