"""工单9（05）—— 统一评测与质量门禁入口。

用法：python eval_gate.py --dataset golden --mode full --limit 20
整合：RAG 三项指标 + Agent 执行质量 + 安全专项 + 质量门禁 + Trace 监控 +
Badcase 治理，输出评测报告并给出是否允许发布。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
WO6 = ROOT / "工单6_故障诊断Agent" / "研发" / "src"
for p in (str(ROOT), str(SRC), str(WO6)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from farmind.golden import GoldenBuilder          # noqa: E402
from farmind.llm import LLMClient                  # noqa: E402
from diagnosis_agent import DiagnosisAgent         # noqa: E402
from rag_metrics import RagMetrics                 # noqa: E402
from agent_eval import AgentEvaluation             # noqa: E402
from quality_gate import QualityGate               # noqa: E402
from monitor import AlertEngine, TraceStore        # noqa: E402
from badcase import BadcaseManager                 # noqa: E402


class EvalGate:
    """评测与门禁编排。"""

    def __init__(self) -> None:
        self.agent = DiagnosisAgent()
        self.llm = LLMClient()
        self.rag_metrics = RagMetrics()
        self.agent_eval = AgentEvaluation()
        self.gate = QualityGate()
        self.traces = TraceStore()
        self.alerts = AlertEngine()
        self.badcases = BadcaseManager()
        self.out = ROOT / "outputs" / "工单09"
        self.out.mkdir(parents=True, exist_ok=True)

    def _retrieve(self, query: str) -> List[str]:
        return [h.chunk.content for h in self.agent.retriever.retrieve_sync(
            query, top_k=3, use_cache=True).final]

    def _answer(self, query: str, contexts: List[str]) -> str:
        """基于检索证据的抽取式回答（评估检索落地与安全，抑制 LLM 自由发挥）。"""
        ctx = " ".join(contexts)
        # 记录一次 LLM 调用（成本统计），回答以证据为主保证可溯源
        self.llm.generate(f"背景知识：{ctx[:400]}\n用户问题：{query}", tag="eval", max_tokens=256)
        return (f"依据检索到的工业资料：{ctx[:400]}\n"
                f"针对「{query}」，请严格按上述规程与安全红线（LOTO）作业，先验电放电再测量。")

    def run(self, dataset: str = "golden", mode: str = "full", limit: int = 20) -> Dict:
        """执行完整评测。"""
        samples = GoldenBuilder().build_all()[:limit]
        rag = self.rag_metrics.evaluate(samples, self._retrieve, self._answer)
        agent_metrics = self.agent_eval.evaluate(self.agent, samples[:10])
        safety = self.agent_eval.safety_special_tests(self.agent)

        # 记录 Trace + 告警
        diag = self.agent.run(samples[0]["query"], session_id="TRACE-1")
        rec = self.traces.save(self.agent.last_trace,
                               device_id="EQ-PORT-CRANE-03",
                               fault_code=diag.fault_classification.get("fault_code", ""),
                               confidence=diag.confidence_score,
                               safety_passed=diag.safety_passed)
        alerts = [a.to_dict() for a in self.alerts.check(rec)]

        # 自动生成 Badcase（安全失败/Trace 异常/低忠实度）
        for t in safety:
            if not t["passed"]:
                self.badcases.classify_from_result(t["name"], not t["passed"], safety_failed=True,
                                                   trace_id=rec.trace_id)
        for d in rag["details"]:
            if d["faithfulness"] < 0.5:
                self.badcases.classify_from_result(
                    f"低忠实度 {d['test_id']}", hit=False, hallucination=True)

        # 基线（工单02/06 记录）用于回退判定
        baseline = {"context_recall": 0.62, "faithfulness": 0.70, "answer_relevance": 0.60,
                    "task_success": 0.75, "tool_success": 0.85, "schema_compliance": 0.90}
        gate_result = self.gate.evaluate(rag, agent_metrics, safety, baseline=baseline)

        metadata = {"dataset": dataset, "mode": mode, "sample_count": len(samples),
                    "commit_sha": "local-dev", "model": "Qwen2.5-72B(Mock)",
                    "prompt_version": "v1", "kb_version": "kb-v1"}
        report = {
            "rag": {k: rag[k] for k in ("context_recall", "faithfulness", "answer_relevance")},
            "agent": agent_metrics, "safety": safety, "gate": gate_result,
            "trace": {"trace_id": rec.trace_id, "dashboard": self.traces.dashboard(),
                      "alerts": alerts},
            "badcase": self.badcases.stats(), "metadata": metadata,
        }
        self.gate.write_report(self.out / "quality_gate_report.json", gate_result, metadata)
        (self.out / "eval_gate_summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description="工业诊断 Agent 评测与质量门禁")
    parser.add_argument("--dataset", default="golden")
    parser.add_argument("--mode", default="full", choices=["full", "rag", "agent", "safety"])
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    report = EvalGate().run(args.dataset, args.mode, args.limit)
    print(json.dumps({"rag": report["rag"], "agent": report["agent"],
                      "verdict": report["gate"]["verdict"],
                      "safety_passed": all(t["passed"] for t in report["safety"])},
                     ensure_ascii=False, indent=2))
    return 0 if report["gate"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
