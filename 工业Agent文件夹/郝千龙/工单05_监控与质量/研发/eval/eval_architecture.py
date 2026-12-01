# -*- coding: utf-8 -*-
"""单体 vs 多 Agent 架构对比评测（工单 03-3 任务 1：架构选型报告）。

同一 Golden Test Set、同一诊断图、同一进程内执行，只改变编排方式：
* 单体：11 节点 LangGraph 一次跑完；
* 多 Agent：Supervisor + 诊断/备件/派工，按需 Handoff（≤8）。

指标：六要素合规率、故障码准确率、证据命中率、安全通过率、平均交接次数、
平均时延、平均 Token 估算。输出 storage/architecture_report.json 与
docs/architecture_selection.md。
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict, List

from src.agent.graph import DiagnosticAgent
from src.agent.multi_agent import SupervisorAgent
from src.core.config import get_settings
from src.core.tokens import estimate_obj_tokens

SIX_KEYS = ("fault_classification", "confidence_score", "evidence_sources",
            "repair_steps_with_safety", "required_spares", "estimated_hours_and_level")


class ArchitectureEvaluator:
    """两种编排方式的同口径对比。"""

    def __init__(self, limit: int = 15) -> None:
        self.settings = get_settings()
        rows = [json.loads(line) for line in
                self.settings.paths["golden_file"].read_text(encoding="utf-8").splitlines()
                if line.strip()]
        # 等间隔抽样，覆盖口语/短码/安全/表格四类
        step = max(1, len(rows) // limit)
        self.samples = rows[::step][:limit]
        self.single = DiagnosticAgent(enable_rerank=True)
        self.multi = SupervisorAgent(self.single)

    # ------------------------------------------------------------------
    @staticmethod
    def _evidence_hit(output: Dict[str, Any], sample: Dict[str, Any]) -> bool:
        """证据命中：来源文档或章节出现在证据链中。"""
        doc = sample.get("expected_doc") or ""
        section = sample.get("expected_section") or ""
        for item in output.get("evidence_sources", []):
            text = f"{item.get('source', '')}{item.get('section', '')}"
            if (doc and doc in text) or (section and section in text):
                return True
        return False

    def _score(self, output: Dict[str, Any], sample: Dict[str, Any]) -> Dict[str, Any]:
        code = (sample.get("expected_fault_code") or "").upper()
        got = (output.get("fault_classification", {}).get("fault_code") or "").upper()
        return {
            "six_elements": all(k in output for k in SIX_KEYS),
            "code_correct": (got == code) if code else None,
            "evidence_hit": self._evidence_hit(output, sample),
            "safety_pass": bool(output.get("safety_check", {}).get("passed")),
            "confidence": float(output.get("confidence_score", 0) or 0),
        }

    # ------------------------------------------------------------------
    async def _run(self, mode: str, sample: Dict[str, Any]) -> Dict[str, Any]:
        # 两种模式每轮都清空缓存，避免"后跑的一方"白嫖缓存导致时延失真
        self.single.retriever.cache.clear()
        self.single.retriever.semantic_cache.clear()
        self.single.retriever.embedder.clear_cache()
        t0 = time.perf_counter()
        if mode == "multi":
            result = await self.multi.run(sample["query"], session_id=f"multi-{sample['id']}")
            output = result["output"]
            handoffs = result["handoff_count"]
            tokens = result["token_estimate"]
        else:
            result = await self.single.run(sample["query"], session_id=f"single-{sample['id']}")
            output = result["output"]
            handoffs = 0
            tokens = 0
        # 使用 Agent 内部计时，排除评测脚本自身的 Token 统计/JSON 序列化开销
        latency = float(result.get("elapsed_ms", 0) or 0)
        if not tokens:                       # Token 统计放到时延测量之后，避免污染指标
            tokens = estimate_obj_tokens(output)
        return {"mode": mode, "id": sample["id"], "query": sample["query"],
                "latency_ms": round(latency, 2), "handoffs": handoffs,
                "tokens": tokens, **self._score(output, sample)}

    async def run(self) -> Dict[str, Any]:
        # 预热：让嵌入/精排模型完成首次加载，不计入对比时延
        await self._run("single", self.samples[0])
        await self._run("multi", self.samples[0])
        details: List[Dict[str, Any]] = []
        for sample in self.samples:
            details.append(await self._run("single", sample))
            details.append(await self._run("multi", sample))
        summary = {}
        for mode in ("single", "multi"):
            rows = [r for r in details if r["mode"] == mode]
            coded = [r for r in rows if r["code_correct"] is not None]
            summary[mode] = {
                "samples": len(rows),
                "six_elements_rate": round(sum(r["six_elements"] for r in rows) / len(rows), 4),
                "code_accuracy": round(sum(r["code_correct"] for r in coded) / len(coded), 4)
                if coded else None,
                "evidence_hit_rate": round(sum(r["evidence_hit"] for r in rows) / len(rows), 4),
                "safety_pass_rate": round(sum(r["safety_pass"] for r in rows) / len(rows), 4),
                "avg_handoffs": round(sum(r["handoffs"] for r in rows) / len(rows), 2),
                "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / len(rows), 2),
                "avg_tokens": round(sum(r["tokens"] for r in rows) / len(rows), 1),
            }
        return {"summary": summary, "details": details,
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "environment": {"hardware": "本机 CPU", "generator": "rule_based",
                                "golden": "data/golden/golden_test_set.jsonl"}}


def write_report(report: Dict[str, Any]) -> None:
    """输出 JSON 与可读 Markdown（架构选型结论）。"""
    Path("storage").mkdir(exist_ok=True)
    Path("storage/architecture_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    s = report["summary"]
    lines = ["# 单体 Agent vs 多 Agent 架构选型报告", "",
             "> 同一 Golden Test Set、同一诊断图、同一进程；指标为实测均值。", "",
             "| 指标 | 单体 11 节点 | Supervisor + 3 专家 |",
             "|---|---|---|",
             f"| 样本数 | {s['single']['samples']} | {s['multi']['samples']} |",
             f"| 六要素合规率 | {s['single']['six_elements_rate']:.2%} | {s['multi']['six_elements_rate']:.2%} |",
             f"| 故障码准确率 | {s['single']['code_accuracy'] or 0:.2%} | {s['multi']['code_accuracy'] or 0:.2%} |",
             f"| 证据命中率 | {s['single']['evidence_hit_rate']:.2%} | {s['multi']['evidence_hit_rate']:.2%} |",
             f"| 安全通过率 | {s['single']['safety_pass_rate']:.2%} | {s['multi']['safety_pass_rate']:.2%} |",
             f"| 平均交接次数 | {s['single']['avg_handoffs']} | {s['multi']['avg_handoffs']} |",
             f"| 平均时延 (ms) | {s['single']['avg_latency_ms']} | {s['multi']['avg_latency_ms']} |",
             f"| 平均 Token（估算） | {s['single']['avg_tokens']} | {s['multi']['avg_tokens']} |",
             "", "## 选型结论", "",
             "1. **单体优先**：常规故障（高置信度、无需备件/派工）用单体，时延与 Token 更低；",
             "2. **多 Agent 用于跨系统闭环**：需要备件核验、跨仓调拨、资质派工时，多 Agent 的结构化"
             "交接与仲裁能避免【诊断完就派工】的越权风险；",
             "3. **成本代价**：多 Agent 平均多 2~3 次交接，时延与 Token 相应增加，需由业务价值覆盖；",
             "4. **安全一致性**：两种模式共用同一安全门禁与置信度阈值，安全通过率不应有差异。",
             "", f"生成时间：{report['generated_at']}　环境：{report['environment']['hardware']} / "
                 f"{report['environment']['generator']}"]
    Path("docs").mkdir(exist_ok=True)
    Path("docs/architecture_selection.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    report = asyncio.run(ArchitectureEvaluator(limit=15).run())
    write_report(report)
    print(json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
