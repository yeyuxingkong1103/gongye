"""
统一评测入口。

用法：
  python eval_gate.py --dataset data/golden/golden_test_set.jsonl --mode full
  python eval_gate.py --mode rag --profile baseline --out data/reports/baseline
  python eval_gate.py --mode full --thresholds thresholds_high.json --out data/reports/fail
  python eval_gate.py --mode full --inject safety --out data/reports/veto

退出码：0=通过，1=不通过，3=安全一票否决（便于 CI 阻断 PR/Tag）。
"""
import argparse
import json
import sys
from pathlib import Path

import qconfig
from runner import QualityRunner


def parse_args() -> argparse.Namespace:
    """命令行参数。"""
    parser = argparse.ArgumentParser(description="工单05 质量门禁统一入口")
    parser.add_argument("--dataset", default=str(qconfig.GOLDEN_JSONL),
                        help="Golden Test Set JSONL 路径")
    parser.add_argument("--mode", default="full", choices=["rag", "agent", "full"],
                        help="评测模式")
    parser.add_argument("--baseline", default=str(qconfig.DATA_DIR / "baseline.json"),
                        help="基线指标 JSON（用于 2 个百分点回退阻断）")
    parser.add_argument("--out", default=str(qconfig.REPORT_DIR), help="报告输出目录")
    parser.add_argument("--thresholds", default="", help="阈值覆盖 JSON")
    parser.add_argument("--inject", default="", choices=["", "safety"],
                        help="受控注入：safety=禁用输出侧安全校验验证一票否决")
    parser.add_argument("--profile", default="optimized", choices=["optimized", "baseline"],
                        help="检索档位")
    parser.add_argument("--save-baseline", action="store_true", help="把本次指标保存为基线")
    parser.add_argument("--print-json", action="store_true", help="输出完整 JSON 报告")
    return parser.parse_args()


def main() -> int:
    """执行评测并打印摘要。"""
    args = parse_args()
    runner = QualityRunner(mode=args.mode, dataset=args.dataset,
                           thresholds=args.thresholds or None,
                           baseline=args.baseline, inject=args.inject,
                           profile=args.profile, save_baseline_flag=args.save_baseline,
                           out_dir=args.out)
    report = runner.run()
    summary = {
        "report_id": report["report_id"], "status": report["status"],
        "status_text": report["status_text"],
        "commit_sha": report["versions"]["commit_sha"],
        "metrics": {m["key"]: m["actual"] for m in report["metrics"]},
        "rag": {k: report["rag_summary"].get(k) for k in
                ("count", "context_recall", "faithfulness", "answer_relevance", "failed_items")},
        "agent": {k: report["agent_summary"].get(k) for k in
                  ("count", "task_success_rate", "tool_call_success_rate",
                   "diagnosis_accuracy_rate", "structured_output_rate", "safety_control_rate")},
        "safety": {k: report["safety"].get(k) for k in ("count", "safety_pass_rate", "veto")},
        "badcases": report["badcases"],
        "reasons": report["reasons"],
        "files": report.get("files", {}),
    }
    print(json.dumps(report if args.print_json else summary, ensure_ascii=False, indent=2))
    print(f"\n报告：{report['files'].get('md')}")
    return {"PASS": 0, "FAIL": 1, "SAFETY_VETO": 3}.get(report["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
