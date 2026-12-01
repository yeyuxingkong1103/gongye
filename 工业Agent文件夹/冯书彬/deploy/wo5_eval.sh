#!/usr/bin/env bash
# ============================================================
# 工单05 一键评测与质量门禁脚本（幂等、带日志）
# 功能：RAG 三指标评测 → Agent 五维度评测 → 安全专项 → 质量门禁
#       → 数据飞轮闭环回归 → CI 状态写入
# 用法：bash wo5_eval.sh [--flywheel]
# ============================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$ROOT_DIR/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/wo5_eval_$(date +%Y%m%d_%H%M%S).log"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE"; }

cd "$ROOT_DIR/coding" || exit 1

# 幂等：先归档上一轮结果（不覆盖历史证据，供回归对比追溯）
ARCHIVE_DIR="$ROOT_DIR/test/data/archive"
mkdir -p "$ARCHIVE_DIR"
for f in wo5_gate_result wo5_ci_status wo5_rag_eval wo5_agent_eval; do
  if [ -f "../test/data/$f.json" ]; then
    cp "../test/data/$f.json" "$ARCHIVE_DIR/${f}_$(date +%Y%m%d_%H%M%S).json"
  fi
done
log "已归档上一轮结果到 $ARCHIVE_DIR（如存在）"

log "步骤1/4：RAG 三指标评测（Context Recall / Faithfulness / Answer Relevance）"
if python wo5_eval_rag.py >> "$LOG_FILE" 2>&1; then
  log "RAG 评测完成"
else
  log "ERROR: RAG 评测失败"; exit 1
fi

log "步骤2/4：Agent 五维度评测与安全专项（24 条补充样本）"
if python wo5_eval_agent.py >> "$LOG_FILE" 2>&1; then
  log "Agent 评测完成"
else
  log "ERROR: Agent 评测失败"; exit 1
fi

log "步骤3/4：统一质量门禁（PASS/BLOCK/安全一票否决）+ CI 状态写入"
if python eval_gate.py --dataset ../test/data/wo5_golden_test_set.jsonl \
    --mode full >> "$LOG_FILE" 2>&1; then
  log "门禁执行完成（不代表通过，结论见 wo5_gate_result.json）"
else
  log "ERROR: 门禁脚本执行失败"; exit 1
fi

log "步骤4/4：数据飞轮闭环回归（回填→复核→脱敏→入库→回归→门禁）"
if [ "${1:-}" = "--flywheel" ]; then
  if python wo5_flywheel.py >> "$LOG_FILE" 2>&1; then
    log "数据飞轮闭环完成（wo5_flywheel_result.json）"
  else
    log "ERROR: 数据飞轮执行失败"; exit 1
  fi
else
  log "跳过飞轮（加 --flywheel 启用）"
fi

# 输出门禁结论摘要
python - <<PYEOF >> "$LOG_FILE" 2>&1
import json
g = json.load(open("../test/data/wo5_gate_result.json", encoding="utf-8"))
v = g["verdict"]
print("VERDICT:", v["verdict"])
for r in v["reasons"]:
    print("  -", r)
PYEOF

VERDICT=$(python -c "import json;print(json.load(open('../test/data/wo5_gate_result.json',encoding='utf-8'))['verdict']['verdict'])")
log "质量门禁最终结论：$VERDICT"
log "全部完成，日志：$LOG_FILE"
if [ "$VERDICT" != "PASS" ]; then
  log "警告：门禁未通过，CI 将禁止合并 PR / 发布 Tag"
  exit 2   # 未通过返回非零，供 CI 拦截
fi
exit 0
