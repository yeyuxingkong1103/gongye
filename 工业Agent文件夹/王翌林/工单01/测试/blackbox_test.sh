#!/usr/bin/env bash
# Scada-LTS 黑盒验收脚本：登录 -> 实时值 -> 告警检索 -> 数据源列表
# 用法：BASE_URL=http://localhost:8080/Scada-LTS bash blackbox_test.sh
set -uo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080/Scada-LTS}"
XID="${XID:-DP_INVERTER_01_DC_VOLT}"
COOKIE="$(mktemp)"
trap 'rm -f "$COOKIE"' EXIT
PASS=0
FAIL=0

check() {
  local name="$1" expected="$2" actual="$3"
  if [ "$actual" = "$expected" ]; then
    echo "PASS  $name  (HTTP $actual)"
    PASS=$((PASS+1))
  else
    echo "FAIL  $name  (期望 $expected，实际 $actual)"
    FAIL=$((FAIL+1))
  fi
}

code=$(curl -s -o /dev/null -w "%{http_code}" -c "$COOKIE" -X POST "$BASE_URL/login.htm" \
  --data-urlencode "username=${SCADA_USER:-admin}" --data-urlencode "password=${SCADA_PASSWORD:-admin}")
check "表单登录" 302 "$code"

body=$(curl -s -b "$COOKIE" -w "\n%{http_code}" "$BASE_URL/api/point_value/getValue/$XID")
code=$(echo "$body" | tail -n1)
check "单点实时值" 200 "$code"
if echo "$body" | head -n-1 | grep -q '"xid"'; then echo "      payload: $(echo "$body" | head -n-1 | cut -c1-160)..."; fi

ev_body=$(curl -s -b "$COOKIE" -X POST "$BASE_URL/api/events/search/" \
  -H "Content-Type: application/json" \
  -d '{"startDate":"2026-11-01","endDate":"2026-11-28","startTime":"00:00","endTime":"23:59","alarmLevel":0,"status":"ACTIVE","eventSourceType":0,"limit":5,"offset":0,"sortBy":["eventId"],"sortDesc":[true]}' \
  -w "\n%{http_code}")
code=$(echo "$ev_body" | tail -n1)
check "活跃告警检索" 200 "$code"
if [ "$code" != "200" ]; then echo "      response: $(echo "$ev_body" | head -n-1 | cut -c1-300)"; fi

code=$(curl -s -o /dev/null -w "%{http_code}" -b "$COOKIE" "$BASE_URL/api/datasources")
check "数据源列表" 200 "$code"

echo "----------------------------------------"
echo "通过 $PASS 项，失败 $FAIL 项"
[ "$FAIL" -eq 0 ]
