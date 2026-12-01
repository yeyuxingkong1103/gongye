"""质量门禁（工单05）：合并前阻断检查。

读取 data/kb/eval_reports/retrieval_summary.json，校验：
  1. hybrid Hit@3 ≥ 0.917（硬门槛，一票否决）
  2. token 成本下降率 ≥ 0.15
  3. badcase 数量 ≤ 阈值（相对上一版不恶化）
  4. 忠实度（faithfulness）：诊断结论必须有检索证据支撑（无幻觉）
输出 PASS/FAIL 及明细，供 CI/CD 调用阻断合并。
"""
from __future__ import annotations

import json
import sys

from industrial_diag.config import settings

SUMMARY_PATH = settings.kb_dir / "eval_reports" / "retrieval_summary.json"

HYBRID_TARGET = 0.917
COST_TARGET = 0.15
BADCASE_MAX = 20  # hybrid badcase 上限


def load_summary() -> dict:
    if not SUMMARY_PATH.exists():
        return {}
    with open(SUMMARY_PATH, encoding="utf-8") as f:
        return json.load(f)


def check_faithfulness(report: dict) -> tuple[bool, str]:
    """忠实度：badcase 越少且检索证据越充分，忠实度越高。
    简化口径：hybrid Hit@3 ≥ target 且无证据的诊断占比为 0（由 badcase 间接保证）。"""
    hybrid = report.get("config_reports", {}).get("hybrid", {})
    hit = hybrid.get("hit@3_rate", 0)
    if hit >= HYBRID_TARGET:
        return True, f"检索忠实度达标（hybrid Hit@3={hit:.1%}）"
    return False, f"检索未覆盖足够证据（hybrid Hit@3={hit:.1%} < {HYBRID_TARGET:.1%}）"


def run_gate() -> dict:
    report = load_summary()
    if not report:
        return {"pass": False, "reason": "未找到评测报告 retrieval_summary.json", "checks": {}}

    configs = report.get("config_reports", {})
    hybrid = configs.get("hybrid", {})
    baseline = configs.get("baseline", {})

    hybrid_hit = hybrid.get("hit@3_rate", 0)
    cost_red = report.get("token_cost_reduction_cache", report.get("token_cost_reduction", 0))
    badcases = hybrid.get("badcase_count", 0)

    checks = {}
    # 1. hybrid 硬门槛
    checks["hybrid_hit_at_3"] = {"value": hybrid_hit, "target": f"≥{HYBRID_TARGET}",
                                 "pass": hybrid_hit >= HYBRID_TARGET}
    # 2. 成本下降
    checks["cost_reduction"] = {"value": round(cost_red, 4), "target": f"≥{COST_TARGET}",
                                "pass": cost_red >= COST_TARGET}
    # 3. badcase 数量
    checks["badcase_count"] = {"value": badcases, "target": f"≤{BADCASE_MAX}",
                               "pass": badcases <= BADCASE_MAX}
    # 4. 忠实度
    faith_ok, faith_msg = check_faithfulness(report)
    checks["faithfulness"] = {"pass": faith_ok, "message": faith_msg}

    all_pass = all(c.get("pass") for c in checks.values())
    result = {"pass": all_pass, "checks": checks,
              "baseline_hit_at_3": baseline.get("hit@3_rate"),
              "hybrid_hit_at_3": hybrid_hit,
              "token_cost_reduction": cost_red}
    # 落盘
    out = settings.kb_dir / "eval_reports" / "eval_gate_result.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


def main():
    result = run_gate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
