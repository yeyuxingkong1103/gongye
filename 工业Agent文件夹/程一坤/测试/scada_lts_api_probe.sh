#!/usr/bin/env bash
# Scada-LTS 接口验证用例（curl 版，交付物 · 测试）
# 用法: bash scada_lts_api_probe.sh [host] [user] [pass]
# 默认: host=http://localhost:8080 user=admin pass=admin
# 说明: 与 scada_lts_api_probe.py 覆盖同一套接口契约，供无 Python 环境快速验证

HOST="${1:-http://localhost:8080}" # 基地址（去掉末尾斜杠）
USER="${2:-admin}" # 用户名
PASS="${3:-admin}" # 密码
AUTH=$(printf '%s:%s' "$USER" "$PASS" | base64) # Basic Auth 凭证

echo "== curl 验证开始: $HOST =="

# ---- TC01 认证: /api/login 探查（会话 Cookie 下发） ----
echo "-- TC01 /api/login --"
curl -s -o /dev/null -w "status=%{http_code}\n" -c cookies.txt "$HOST/api/login"
echo "cookies: $(grep -c JSESSIONID cookies.txt 2>/dev/null || echo 0) 条 JSESSIONID"

# ---- TC02 接口1: 单测点实时快照（数值/时间戳/质量位） ----
echo "-- TC02 getValue/DP_INVERTER_01_DC_VOLT --"
curl -s -H "Authorization: Basic $AUTH" "$HOST/api/point_value/getValue/DP_INVERTER_01_DC_VOLT" | head -c 400
echo

# ---- TC03 接口1: 批量测点快照 ----
echo "-- TC03 getLatestValues --"
curl -s -H "Authorization: Basic $AUTH" \
  "$HOST/api/point_value/getLatestValues?xids=DP_MOTOR_01_CURRENT_U,DP_MOTOR_01_CURRENT_V,DP_MOTOR_01_CURRENT_W,DP_INVERTER_01_TEMP" \
  | head -c 600
echo

# ---- TC04 接口2: 活跃告警检索（ERR04 类硬编码事件） ----
echo "-- TC04 events/search --"
curl -s -H "Authorization: Basic $AUTH" \
  "$HOST/api/events/search?acknowledged=false&alarmLevel=LEVEL_URGENT" | head -c 600
echo

echo "== 验证结束：请按返回 JSON 中 value/ts/quality 与事件条目人工核对验收 =="
