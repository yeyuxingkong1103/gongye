#!/usr/bin/env bash
# ============================================================
# 健康检查：逐服务检查容器健康状态 + 网关 HTTP 健康端点
# 用法：bash scripts/healthcheck.sh
# 退出码：0=全部健康；1=存在异常；被裁剪的服务显示 SKIP 不判失败
# ============================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$DEPLOY_DIR"

# 与 docker-compose.yml 中 container_name 一致
SERVICES=(agent-api qdrant neo4j redis mysql nginx)
FAILED=0

echo "==================== 容器健康检查 ===================="
printf "%-14s %-12s %s\n" "服务" "状态" "说明"
printf "%-14s %-12s %s\n" "--------------" "------------" "--------------------------"

for svc in "${SERVICES[@]}"; do
  if ! docker container inspect "$svc" >/dev/null 2>&1; then
    printf "%-14s %-12s %s\n" "$svc" "SKIP" "容器不存在（轻量裁剪模式已移除）"
    continue
  fi
  running="$(docker inspect --format '{{.State.Running}}' "$svc" 2>/dev/null || echo false)"
  health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$svc" 2>/dev/null || echo none)"
  if [[ "$running" != "true" ]]; then
    printf "%-14s %-12s %s\n" "$svc" "ERROR" "容器未运行"
    FAILED=1
  elif [[ "$health" == "unhealthy" ]]; then
    printf "%-14s %-12s %s\n" "$svc" "UNHEALTHY" "健康检查失败，请查日志"
    FAILED=1
  elif [[ "$health" == "starting" ]]; then
    printf "%-14s %-12s %s\n" "$svc" "STARTING" "启动中，请稍后重试"
    FAILED=1
  else
    printf "%-14s %-12s %s\n" "$svc" "OK" "运行正常（health=${health}）"
  fi
done

echo
echo "==================== 网关 HTTP 检查 ===================="
HTTP_PORT="$(grep -E '^HTTP_PORT=' "$DEPLOY_DIR/.env" 2>/dev/null | cut -d= -f2 | tr -d '\r')"
HTTP_PORT="${HTTP_PORT:-80}"
if command -v curl >/dev/null 2>&1; then
  if curl -fsS --max-time 10 "http://127.0.0.1:${HTTP_PORT}/health" >/dev/null 2>&1; then
    echo "网关 /health 返回 200：OK"
  else
    echo "网关 /health 不可达：ERROR（检查 nginx 与 agent-api）" >&2
    FAILED=1
  fi
else
  echo "未安装 curl，跳过 HTTP 检查（容器状态检查已完成）"
fi

echo
if [[ "$FAILED" -eq 0 ]]; then
  echo "结论：全部服务健康。"
else
  echo "结论：存在异常服务。排查命令：docker compose -f '$DEPLOY_DIR/docker-compose.yml' logs -f <服务名>" >&2
fi
exit "$FAILED"
