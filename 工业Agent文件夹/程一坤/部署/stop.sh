#!/usr/bin/env bash
# =============================================================================
# 服务结束脚本（Linux 生产）
# 用途：停止全部服务（容器 or 本地进程），数据卷保留不丢数据
# 用法：bash stop.sh [--dev | --hard]
# --dev : 停止 start.sh --dev 起的本地后端进程（按 run/*.pid）
# --hard : 强制停止并删除容器网络（保留数据卷），用于彻底清理
# 默认 : docker compose down（保留 Volume 数据）
# 幂等：重复执行不会报错（进程不存在/容器已停均视为成功）。
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")" # 始终以 部署/ 为工作目录

MODE="${1:---prod}" # 默认生产模式
COMPOSE="docker compose -f docker-compose.yml --env-file .env"
PID_DIR="$(dirname "$0")/run"

log() { echo "[$(date +'%F %T')] $*"; }

stop_local_procs() {
  log "→ 停止本地后端进程（--dev 模式）..."
  if [ ! -d "$PID_DIR" ]; then log " 无 run/ 目录，跳过"; return; fi
  for pf in "$PID_DIR"/*.pid; do
    [ -f "$pf" ] || continue
    pid=$(cat "$pf")
    name=$(basename "$pf" .pid)
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null && log " ✅ 已停止 $name (pid=$pid)"
      # 宽限 3 秒后仍未退出则强杀
      for _ in 1 2 3; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null && log " ⚠ 强杀 $name"
    else
      log " $name 已不在运行，跳过"
    fi
    rm -f "$pf"
  done
}

stop_containers() {
  log "→ 停止 Docker Compose 服务..."
  if ! command -v docker >/dev/null 2>&1; then
    log " docker 不存在，跳过"; return
  fi
  if [ "$MODE" = "--hard" ]; then
    log " --hard：停止并移除容器（数据卷保留）..."
    $COMPOSE down --remove-orphans
  else
    log " 正常停止（保留容器与数据卷）..."
    $COMPOSE stop
  fi
  log " ✅ 容器已停止"
}

verify() {
  log "---- 停止后核验 ----"
  local left=0
  for port in 8123 8010 8501; do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:$port/health" || echo 000)
    [ "$code" != "000" ] && { log " ⚠ 端口 $port 仍有响应 ($code)"; left=1; } \
      || log " ✅ 端口 $port 已关闭"
  done
  if command -v docker >/dev/null 2>&1; then
    running=$($COMPOSE ps --format '{{.Names}}' 2>/dev/null | grep -c . || true)
    [ "$running" -gt 0 ] && log " ⚠ 仍有 $running 个容器在运行（可能是 --prod 的 stop 保留了容器状态）" \
      || log " ✅ 无运行容器"
  fi
  [ $left -eq 0 ] && log "✅ 结束完成，数据卷未删除（数据安全）"
}

main() {
  log "========== 服务结束开始（模式：$MODE）=========="
  case "$MODE" in
    --dev) stop_local_procs ;;
    *) stop_containers ;;
  esac
  verify
  log "重启：bash start.sh $MODE"
}
main "$@"
