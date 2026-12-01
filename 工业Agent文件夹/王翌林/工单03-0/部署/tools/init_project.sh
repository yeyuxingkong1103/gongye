#!/usr/bin/env bash
# 从脚本位置定位工作区；仅初始化本工单，不更改上游工单。
set -euo pipefail
WO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROOT="$(dirname "$WO")"
ASSET="$WO/研发/资产"
mkdir -p "$WO"/{设计,研发/src,研发/web,测试/tests,测试/data/eval,优化/data/eval,优化/jmeter,部署/configs,部署/deploy}
mkdir -p "$ASSET"/{knowledge,dictionary,integration,raw/drawings,raw/tables}
mkdir -p "$WO/data"/{index,graph,store}
# 上游知识与只读运行资产按语义读取，源码统一由各工单的研发/src承载。
cp -r "$ROOT/工单02/研发/data/knowledge_base/." "$ASSET/knowledge/"
cp "$ROOT/工单01/研发/assets/术语词典/工业黑话与规范术语映射词典V1.0.json" "$ASSET/dictionary/jargon_dict_v1.json"
for name in workorder_six_elements.schema.json scada_api_contract.json; do
  cp "$ROOT/工单01/设计/02_数据源与接口/$name" "$ASSET/integration/"
done
cp "$ROOT/工单01/研发/assets/scada_points.json" "$ASSET/integration/"
for name in erp_spare_mock.json eam_workorder_mock.json eam_technicians_mock.json; do
  cp "$ROOT/工单01/测试/fixtures/$name" "$ASSET/integration/"
done
# 黄金集属于测试，历史检索对照属于优化；不覆盖持久数据库和运行日志。
cp "$ROOT/工单02/测试/data/golden_qa_v1.jsonl" "$WO/测试/data/eval/golden_qa_v1.jsonl"
cp "$ROOT/工单02/优化/eval_results_raw.json" "$WO/优化/data/eval/wo02_baseline_results.json"
echo "初始化完成：$WO"
