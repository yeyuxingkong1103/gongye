#!/usr/bin/env bash
# 工单03 工业智能诊断Agent全链路启动脚本（幂等、带日志）
set -uo pipefail
BASE="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$BASE/deploy/logs/start_wo3.log"
mkdir -p "$BASE/deploy/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
log "=== 启动工单03全链路 ==="
cd "$BASE/coding" || exit 1
# 各模块主函数映射（模块无 __main__ 入口，显式调用以保证真实执行）
run_step() {
  local label="$1"; shift
  log "执行 $label"
  python -c "$*" >>"$LOG" 2>&1 || log "WARN: $label 返回非0"
}
run_step "wo3_ke_parse"  "import wo3_ke_parse as m; print(m.build_asset_inventory())"
run_step "wo3_ke_chunk"  "import wo3_ke_chunk as m; print(m.run_chunk_eval())"
run_step "wo3_ke_graph"  "import wo3_ke_graph as m; print(m.build_graph())"
run_step "wo3_struct_eval" "import wo3_ke_struct_eval as m; print(m.run_structure_eval())"
run_step "wo3_ir_eval"   "import wo3_ir_eval as m; e=m.HybridEvaluator(); print(e.evaluate()); print(e.badcase_fixes())"
run_step "wo3_agent"     "import wo3_agent_run as m; print(m.DiagnosisAgentRunner([],[]).run())"
run_step "wo3_workorder" "import wo3_wo_run as m; print(m.WorkOrderRunner().run())"
run_step "wo3_e2e"       "import wo3_e2e as m; print(m.EndToEndVerifier().run())"
log "=== 全链路完成，结果见 test/data/wo3_*.json ==="
