#!/usr/bin/env bash
# ============================================================
# A6 本地 CI 门禁启动脚本（幂等、带日志）
# 功能：调用 test/t12_local_ci_gate.py 做只读校验（编译/行数/基线
#       sha256/默认零回归/门禁 verdict），结论写自身状态 JSON。
# 边界：本地门禁真实执行；GitHub Actions / 分支保护 / PR 检查
#       需远程仓库与平台授权，本机不冒充平台 CI。
# 用法：bash deploy/local_ci_gate.sh
# 返回：0=PASS（本地检查全过）；2=BLOCK；1=脚本错误
# ============================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$ROOT_DIR/deploy/logs"
LOG_FILE="$LOG_DIR/local_ci_gate.log"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE"; }

# 幂等：Python 解释器可注入（默认 python），重复运行只追加日志、
#       覆盖自身状态文件 t12_local_ci_gate.json，不改任何历史结果。
PY="${PYTHON_BIN:-python}"

log "INFO A6 本地 CI 门禁启动（只读校验，非平台 CI）"
if ! "$PY" -c "import sys" >/dev/null 2>&1; then
  log "ERROR 未找到可用 Python，请设置 PYTHON_BIN"
  exit 1
fi

"$PY" "$ROOT_DIR/test/t12_local_ci_gate.py" >> "$LOG_FILE" 2>&1
RC=$?
if [ "$RC" -eq 0 ]; then
  log "PASS 本地检查全部通过（结论见 test/data/t12_local_ci_gate.json）"
elif [ "$RC" -eq 2 ]; then
  log "BLOCK 本地检查存在未通过项，禁止合并 PR / 发布 Tag"
else
  log "ERROR 门禁脚本执行异常 rc=$RC"
fi
log "INFO 日志：$LOG_FILE"
exit "$RC"
