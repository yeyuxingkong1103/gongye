# -*- coding: utf-8 -*-
"""MCP 工具选择评测（工单 03-4：Tool Selection 报告）。

运行：python -m eval.tool_selection
输出：storage/tool_selection_report.json、docs/tool_selection.md
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core.config import get_settings
from src.mcp.selector import ToolSelector, build_cases


class ToolSelectionEvaluator:
    """对 12 条评测集计算 Top-1 准确率、澄清命中率与逐条明细。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.selector = ToolSelector()

    def run(self):
        rows = []
        for case in build_cases():
            result = self.selector.select(case["query"])
            selected = result["selected"]
            rows.append({
                "query": case["query"], "expected": case["expected"],
                "selected": selected, "confidence": result["confidence"],
                "correct": selected == case["expected"],
                "reason": result["reason"],
            })
        total = len(rows)
        correct = sum(1 for r in rows if r["correct"])
        clarify = sum(1 for r in rows if r["expected"] is None)
        clarify_ok = sum(1 for r in rows if r["expected"] is None and r["selected"] is None)
        return {
            "dataset": "tool_selection_cases", "total": total, "correct": correct,
            "accuracy": round(correct / total, 4),
            "clarification_cases": clarify,
            "clarification_accuracy": round(clarify_ok / clarify, 4) if clarify else 0.0,
            "rows": rows,
        }


def main() -> None:
    report = ToolSelectionEvaluator().run()
    storage = Path("storage")
    storage.mkdir(exist_ok=True)
    (storage / "tool_selection_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# MCP Tool Selection 评测报告", "",
             f"- 用例数：{report['total']}",
             f"- Top-1 准确率：**{report['accuracy']:.2%}**",
             f"- 应澄清样本准确率：**{report['clarification_accuracy']:.2%}**", "",
             "| # | 查询 | 期望工具 | 实际选择 | 置信度 | 结论 |",
             "|---|---|---|---|---|---|"]
    for i, row in enumerate(report["rows"], 1):
        mark = "PASS" if row["correct"] else "FAIL"
        lines.append(f"| {i} | {row['query']} | {row['expected'] or '（澄清）'} | "
                     f"{row['selected'] or '（澄清）'} | {row['confidence']:.2f} | {mark} |")
    lines += ["", f"生成时间：{report.get('generated_at', '本次运行')}"]
    Path("docs").mkdir(exist_ok=True)
    Path("docs/tool_selection.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"accuracy": report["accuracy"],
                      "clarification_accuracy": report["clarification_accuracy"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
