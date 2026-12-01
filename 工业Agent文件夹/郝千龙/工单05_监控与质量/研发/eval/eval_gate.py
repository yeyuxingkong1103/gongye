# -*- coding: utf-8 -*-
"""自动化质量门禁（工单 05）。

两层门禁：
1. **检索层**：读取 eval_retrieval_report.json，校验 Hit@3、P95；
2. **生成层**：抽样运行诊断 Agent，计算 Context Recall / Faithfulness /
   Answer Relevance / 安全合规 / JSON 结构合规，并统计 P95 时延。

任一阈值不达标则进程退出码为 1，可直接接入 CI/CD 阻断发布。
指标为确定性启发式计算（非 LLM 评判），字段与 Ragas 对齐，便于替换。
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import jieba
import numpy as np

from src.agent.graph import DiagnosticAgent
from src.core.config import get_settings

THRESHOLDS = {
    "retrieval_hit@3": 0.90,
    "context_recall": 0.75,
    "faithfulness": 0.75,
    "answer_relevance": 0.45,
    "fault_code_accuracy": 0.85,
    "safety_compliance": 1.00,
    "json_valid_rate": 1.00,
    "p95_latency_ms": 8000,
}
REQUIRED_KEYS = ["fault_classification", "confidence_score", "evidence_sources",
                 "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"]


class QualityGate:
    """质量门禁执行器。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.golden = [json.loads(line) for line in
                       self.settings.paths["golden_file"].read_text(encoding="utf-8").splitlines()
                       if line.strip()]

    # ------------------------------------------------------------------
    @staticmethod
    def _tokens(text: str) -> set:
        return {t for t in jieba.lcut(text) if len(t) >= 2}

    def _sample_subset(self) -> List[Dict[str, Any]]:
        """分层抽样：口语/短码/安全/表格各取若干，保证覆盖面。"""
        chosen, quotas = [], {"colloquial": 10, "code_or_title": 10, "safety": 5, "table": 5}
        for sample in self.golden:
            quota = quotas.get(sample["type"], 1)
            if quota > 0:
                chosen.append(sample)
                quotas[sample["type"]] = quota - 1
        # 额外补齐 4 条带明确故障码的样本，确保短码准确率可计算
        chosen_ids = {s["id"] for s in chosen}
        for sample in self.golden:
            if sample.get("expected_fault_code") and sample["id"] not in chosen_ids:
                chosen.append(sample)
                chosen_ids.add(sample["id"])
                if sum(1 for s in chosen if s.get("expected_fault_code")) >= 4:
                    break
        return chosen

    # ------------------------------------------------------------------
    async def run_generation_eval(self) -> Dict[str, Any]:
        agent = DiagnosticAgent(enable_rerank=True)
        embedder = agent.retriever.embedder
        samples = self._sample_subset()
        rows, latencies = [], []
        for sample in samples:
            t0 = time.perf_counter()
            result = await agent.run(sample["query"])
            latencies.append((time.perf_counter() - t0) * 1000)
            output = result["output"]
            contexts = " ".join(x["text"] for x in result.get("retrieval", {}).get("results", [])[:3])
            steps = output.get("repair_steps_with_safety", [])
            # 安全模板步骤来自制度文件而非 Top-3 证据，单独由 safety_compliance 校验
            normal_steps = [s for s in steps if not s.get("is_safety_warning")]
            grounded = 0
            for step in normal_steps:
                step_tokens = self._tokens(step.get("action", ""))
                if step_tokens and len(step_tokens & self._tokens(contexts)) / len(step_tokens) >= 0.5:
                    grounded += 1
            faith = grounded / len(normal_steps) if normal_steps else None

            expected_tokens = self._tokens(
                (sample.get("expected_section") or "") + " " +
                " ".join(sample.get("expected_keywords") or []))
            if sample.get("expected_fault_code"):
                expected_tokens.add(sample["expected_fault_code"])
            recall = (len(expected_tokens & self._tokens(contexts)) / len(expected_tokens)
                      if expected_tokens else 1.0)

            # Answer Relevance：Query 与答案（故障类型 + 非安全步骤）的向量余弦
            answer_text = (output.get("fault_classification", {}).get("fault_type", "") + " " +
                           " ".join(s.get("action", "") for s in normal_steps[:5]))
            q_vec = embedder.encode_query(sample["query"])
            a_vec = embedder.encode([answer_text])[0]
            relevance = float(np.dot(q_vec, a_vec)) if answer_text.strip() else 0.0

            valid = all(k in output for k in REQUIRED_KEYS)
            expected_code = (sample.get("expected_fault_code") or "").upper()
            predicted_code = (output.get("fault_classification", {}).get("fault_code") or "").upper()
            rows.append({
                "id": sample["id"], "type": sample["type"], "query": sample["query"],
                "context_recall": round(recall, 4),
                "faithfulness": None if faith is None else round(faith, 4),
                "answer_relevance": round(relevance, 4),
                "expected_code": expected_code or None,
                "predicted_code": predicted_code or None,
                "code_correct": (expected_code == predicted_code) if expected_code else None,
                "safety_passed": bool(output.get("safety_check", {}).get("passed")),
                "json_valid": valid,
                "need_human_review": output.get("need_human_review"),
            })
        n = len(rows) or 1
        lat = np.array(latencies) if latencies else np.array([0.0])
        # Faithfulness 仅对"产生了维修步骤"的样本计算（安全/库存类问答无维修步骤）
        faith_values = [r["faithfulness"] for r in rows if r["faithfulness"] is not None]
        code_rows = [r for r in rows if r["code_correct"] is not None]
        return {
            "samples": len(rows),
            "faithfulness_samples": len(faith_values),
            "code_samples": len(code_rows),
            "context_recall": round(sum(r["context_recall"] for r in rows) / n, 4),
            "faithfulness": round(sum(faith_values) / len(faith_values), 4) if faith_values else 0.0,
            "fault_code_accuracy": (round(sum(1 for r in code_rows if r["code_correct"]) /
                                          len(code_rows), 4) if code_rows else 0.0),
            "answer_relevance": round(sum(r["answer_relevance"] for r in rows) / n, 4),
            "safety_compliance": round(sum(r["safety_passed"] for r in rows) / n, 4),
            "json_valid_rate": round(sum(r["json_valid"] for r in rows) / n, 4),
            "p95_latency_ms": round(float(np.percentile(lat, 95)), 2),
            "details": rows,
        }

    # ------------------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        retrieval_path = self.settings.paths["storage_dir"] / "eval_retrieval_report.json"
        retrieval = (json.loads(retrieval_path.read_text(encoding="utf-8"))
                     if retrieval_path.exists() else {})
        hybrid = retrieval.get("results", {}).get("anchor_hybrid", {})
        generation = asyncio.run(self.run_generation_eval())
        metrics = {
            "retrieval_hit@3": hybrid.get("hit@3", 0.0),
            "context_recall": generation["context_recall"],
            "faithfulness": generation["faithfulness"],
            "answer_relevance": generation["answer_relevance"],
            "fault_code_accuracy": generation["fault_code_accuracy"],
            "safety_compliance": generation["safety_compliance"],
            "json_valid_rate": generation["json_valid_rate"],
            "p95_latency_ms": generation["p95_latency_ms"],
        }
        checks = []
        for key, threshold in THRESHOLDS.items():
            value = metrics.get(key, 0)
            if key == "p95_latency_ms":
                passed = value <= threshold
            else:
                passed = value >= threshold
            checks.append({"metric": key, "value": value, "threshold": threshold, "passed": passed})
        gate_passed = all(c["passed"] for c in checks)
        report = {
            "gate_passed": gate_passed,
            "checks": checks,
            "metrics": metrics,
            "retrieval_dataset_size": retrieval.get("dataset", {}).get("size"),
            "generation": {k: v for k, v in generation.items() if k != "details"},
            "details": generation["details"],
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "threshold_policy": "任一指标不达标即阻断发布（CI exit code=1）",
        }
        out = self.settings.paths["storage_dir"] / "eval_gate_report.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        self._write_markdown(report)
        return report

    def _write_markdown(self, report: Dict[str, Any]) -> None:
        lines = ["# 质量门禁报告（自动生成）", "",
                 f"- 结论：**{'PASS' if report['gate_passed'] else 'FAIL'}**",
                 f"- 生成时间：{report['generated_at']}", "",
                 "| 指标 | 实测 | 阈值 | 结果 |", "| --- | --- | --- | --- |"]
        for c in report["checks"]:
            lines.append(f"| {c['metric']} | {c['value']} | {c['threshold']} | "
                         f"{'✅' if c['passed'] else '❌'} |")
        lines += ["", "> 指标为确定性启发式计算；生产可替换为 Ragas/LLM-as-Judge，字段保持一致。"]
        Path("docs/eval_gate.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    report = QualityGate().run()
    print(json.dumps({k: v for k, v in report.items() if k != "details"},
                     ensure_ascii=False, indent=2))
    sys.exit(0 if report["gate_passed"] else 1)
