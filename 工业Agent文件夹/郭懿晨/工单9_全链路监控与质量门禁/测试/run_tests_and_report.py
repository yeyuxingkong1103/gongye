"""工单9（05）测试执行器：跑 unittest + 生成指标/门禁/监控截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单9_全链路监控与质量门禁" / "研发" / "src"),
          str(ROOT / "工单6_故障诊断Agent" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                    # noqa: E402
from eval_gate import EvalGate             # noqa: E402


class Recorder(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.records = []

    def addSuccess(self, t):
        super().addSuccess(t); self.records.append((t.shortDescription() or t.id().split(".")[-1], True))

    def addFailure(self, t, e):
        super().addFailure(t, e); self.records.append((t.shortDescription() or t.id().split(".")[-1], False))

    def addError(self, t, e):
        super().addError(t, e); self.records.append((t.shortDescription() or t.id().split(".")[-1], False))


def main() -> dict:
    suite = unittest.TestLoader().discover(str(TEST_DIR), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2, resultclass=Recorder).run(suite)
    viz.test_report_image([n for n, _ in result.records], [ok for _, ok in result.records],
                          "工单9 单元测试结果", SHOT / "01_单元测试通过情况.png")

    report = EvalGate().run("golden", "full", limit=10)
    rag = report["rag"]
    agent = report["agent"]

    viz.bar_chart(["Context Recall", "Faithfulness", "Answer Relevance"],
                  [rag["context_recall"], rag["faithfulness"], rag["answer_relevance"]],
                  "工单9 RAG 三项核心指标", SHOT / "02_RAG三指标.png",
                  ylabel="得分", color="#2E86DE")

    viz.bar_chart(["任务成功率", "工具成功率", "Schema合规率"],
                  [agent["task_success"], agent["tool_success"], agent["schema_compliance"]],
                  "工单9 Agent 执行质量", SHOT / "03_Agent质量.png",
                  ylabel="比率", color="#10AC84")

    safety = report["safety"]
    viz.bar_chart([t["name"] for t in safety], [1 if t["passed"] else 0 for t in safety],
                  "工单9 工业安全专项（1=通过）", SHOT / "04_安全专项.png",
                  ylabel="通过", color="#EE5A24", fmt="{:.0f}")

    dash = report["trace"]["dashboard"]
    # 节点耗时（从 trace 回放）
    from monitor import TraceStore
    # 用 dashboard 的 slowest_node 无法画，改为画聚合关键指标
    viz.bar_chart(["请求数", "低置信", "安全失败", "降级"],
                  [dash["requests"], dash["low_confidence"], dash["safety_failed"], dash["degraded"]],
                  "工单9 Trace 监控面板", SHOT / "05_Trace监控.png",
                  ylabel="数量", color="#5f27cd", fmt="{:.0f}")

    bc = report["badcase"]
    by_type = bc.get("by_type", {})
    if by_type:
        viz.bar_chart(list(by_type.keys()), list(by_type.values()),
                      "工单9 Badcase 缺陷分布", SHOT / "06_Badcase分布.png",
                      ylabel="数量", color="#F79F1F", fmt="{:.0f}")

    gate = report["gate"]
    body = (f"质量门禁结论: {gate['verdict']}\nCI 状态: {gate['ci_status']}\n原因: {gate['reason']}\n\n"
            "指标检查:\n")
    for c in gate["checks"]:
        body += f"  {'✅' if c['passed'] else '❌'} {c['name']}={c['value']} (阈值 {c['threshold']})\n"
    body += "\n安全专项:\n" + "\n".join(
        f"  {'✅' if t['passed'] else '❌'} {t['name']}: {t.get('detail', '')}" for t in safety)
    viz.text_panel("工单9 质量门禁判定", body, SHOT / "07_门禁判定.png")

    out = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "rag": rag, "agent": agent, "safety": safety,
        "gate": gate, "badcase": bc, "trace": report["trace"],
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ["tests_total", "tests_passed", "tests_failed"]},
                     ensure_ascii=False))
    print("门禁:", gate["verdict"], "| RAG:", rag, "| Agent:", agent)
    return out


if __name__ == "__main__":
    main()
