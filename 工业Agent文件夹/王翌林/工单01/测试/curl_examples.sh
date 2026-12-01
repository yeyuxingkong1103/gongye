#!/usr/bin/env bash
# Scada-LTS REST API 验证用例（curl 版，v2.7.8.1 实测）
# 用法：BASE_URL=http://localhost:8080/Scada-LTS bash curl_examples.sh
# 前置：已按部署说明启动 Scada-LTS，且存在测点 DP_INVERTER_01_DC_VOLT
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080/Scada-LTS}"
USER_NAME="${SCADA_USER:-admin}"
PASSWORD="${SCADA_PASSWORD:-admin}"
XID="${XID:-DP_INVERTER_01_DC_VOLT}"
COOKIE_JAR="$(mktemp)"
trap 'rm -f "$COOKIE_JAR"' EXIT

echo "== 0. 表单登录（获取 JSESSIONID） =="
curl -sS -c "$COOKIE_JAR" -b "$COOKIE_JAR" -X POST "$BASE_URL/login.htm" \
  --data-urlencode "username=$USER_NAME" \
  --data-urlencode "password=$PASSWORD" \
  -o /dev/null -w "HTTP %{http_code} -> %{redirect_url}\n"

echo "== 1. 单点实时值 =="
curl -sS -b "$COOKIE_JAR" "$BASE_URL/api/point_value/getValue/$XID" \
  -w "\nHTTP %{http_code}\n"

echo "== 2. 批量实时值（工单约定端点；2.7.8 返回 404 时由 Python 客户端回退逐点查询） =="
curl -sS -b "$COOKIE_JAR" "$BASE_URL/api/point_value/getLatestValues?xids=$XID" \
  -w "\nHTTP %{http_code}\n"

echo "== 3. 活跃告警检索（POST /api/events/search/） =="
curl -sS -b "$COOKIE_JAR" -X POST "$BASE_URL/api/events/search/" \
  -H "Content-Type: application/json" \
  -d '{"startDate":"2026-11-01","endDate":"2026-11-28","startTime":"00:00","endTime":"23:59","alarmLevel":0,"status":"ACTIVE","eventSourceType":0,"limit":20,"offset":0,"sortBy":["eventId"],"sortDesc":[true]}' \
  -w "\nHTTP %{http_code}\n"

echo "== 4. 数据源与测点启停（运维辅助） =="
curl -sS -b "$COOKIE_JAR" "$BASE_URL/api/datasource/toggle?id=1" -w "\nHTTP %{http_code}\n"
curl -sS -b "$COOKIE_JAR" "$BASE_URL/api/datasource/datapoints/enable?id=1" -w "\nHTTP %{http_code}\n"
