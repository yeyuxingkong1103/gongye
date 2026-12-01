#!/usr/bin/env bash
# 启动三个 Mock 服务（后台 nohup），日志写 logs/*.log，PID 写 pids/*.pid
set -uo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CODE_DIR="$(dirname "$BASE_DIR")/研发/代码"
LOG_DIR="$BASE_DIR/logs"
PID_DIR="$BASE_DIR/pids"
mkdir -p "$LOG_DIR" "$PID_DIR"

# 优先使用 install.sh 创建的 venv
if [ -x "$BASE_DIR/.venv/bin/python" ]; then
  PYTHON_BIN="$BASE_DIR/.venv/bin/python"
else
  PYTHON_BIN="${PYTHON_BIN:-python3}"
fi

SERVICES=(
  "scada:scada_connector.mock_server:18080"
  "erp:erp_eam_mock.erp_server:18081"
  "eam:erp_eam_mock.eam_server:18082"
)

START_LOG="$LOG_DIR/start_all.log"
echo "===== $(date '+%Y-%m-%d %H:%M:%S') 启动开始 =====" >> "$START_LOG"
echo "Python：$PYTHON_BIN" >> "$START_LOG"

for item in "${SERVICES[@]}"; do
  IFS=":" read -r name module port <<< "$item"
  LOG_FILE="$LOG_DIR/$name.log"
  PID_FILE="$PID_DIR/$name.pid"

  # 已在监听则跳过，避免重复进程抢端口
  if curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1; then
    echo "[$name] 端口 $port 已有服务在运行，跳过" | tee -a "$START_LOG"
    continue
  fi

  cd "$CODE_DIR"
  nohup "$PYTHON_BIN" -u -m "$module" > "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  echo "[$name] 已启动 module=$module port=$port pid=$(cat "$PID_FILE") log=$LOG_FILE" | tee -a "$START_LOG"
done

# 等待三个端口就绪（最多 40 秒）
for _ in $(seq 1 40); do
  ok=0
  for item in "${SERVICES[@]}"; do
    IFS=":" read -r name module port <<< "$item"
    curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && ok=$((ok + 1))
  done
  if [ "$ok" -eq 3 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') 三服务健康检查通过（3/3）" | tee -a "$START_LOG"
    break
  fi
  sleep 1
done

echo "首页：Scada http://127.0.0.1:18080/  ERP http://127.0.0.1:18081/  EAM http://127.0.0.1:18082/"
