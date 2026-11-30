#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 任务5 / 硬指标 —— RAG 评测器。
职责：Golden Test Set 100+ 批量评测、Hit@3/Recall@3/MRR、20+ Badcase 复测、
      有/无缓存 Token 成本对比、评测报告 JSON 落盘。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：所有指标均为本机真实计算；Baseline 78% 为引用工单02基线（非本机实测）。
=============================================================================
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from enhanced_rag_service import EnhancedRAGService


@dataclass
class GoldenCase:
    """金测集单条：Query + 期望命中的 chunk_id 列表。"""
    test_id: str
    query: str
    expected: list[str]
    category: str = ""


class RAGEvaluator:
    """评测器：批量检索 + 指标计算 + 成本对比 + 报告生成。"""

    def __init__(self, service: EnhancedRAGService, golden_path: str | Path,
                 badcases_path: str | Path | None = None,
                 report_path: str | Path | None = None) -> None:
        self.service = service
        self.golden_path = Path(golden_path)
        self.badcases_path = Path(badcases_path) if badcases_path else None
        self.report_path = Path(report_path) if report_path else \
            self.golden_path.parent / "eval_report.json"

    # ------------------------------------------------------------------
    def load_golden(self) -> list[GoldenCase]:
        """加载 JSONL 金测集。"""
        cases = []
        with self.golden_path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    d = json.loads(line)
                    cases.append(GoldenCase(
                        d["test_id"], d["query"],
                        d.get("expected_chunks", [d.get("expected_chunk", "")]),
                        d.get("category", "")))
        return cases

    # ------------------------------------------------------------------
    @staticmethod
    def metrics(cases: list[GoldenCase], results: list[dict[str, Any]]) -> dict[str, Any]:
        """计算 Hit@3 / Recall@3 / MRR / 错误分类（真实计算）。"""
        hit = recall_sum = rr_sum = 0
        errors: dict[str, int] = {}
        for case, res in zip(cases, results):
            top3 = [x["chunk_id"] for x in res["top3"]]
            expected = set(case.expected)
            got = expected & set(top3)
            if got:
                hit += 1
                rank = next(i for i, cid in enumerate(top3, 1) if cid in got)
                rr_sum += 1.0 / rank
                recall_sum += len(got) / len(expected)
            else:
                status = res["retrieval"]["reranker_status"]
                key = f"未命中-{status}"
                errors[key] = errors.get(key, 0) + 1
        n = max(len(cases), 1)
        return {"total": len(cases), "hit_at_3": round(hit / n, 4),
                "recall_at_3": round(recall_sum / n, 4),
                "mrr": round(rr_sum / n, 4), "hit_count": hit,
                "error_distribution": errors}

    # ------------------------------------------------------------------
    async def _eval_round(self, cases: list[GoldenCase]) -> tuple[list[dict[str, Any]], int]:
        """评测一轮：逐条检索并累计 Token 成本。"""
        results, tokens = [], 0
        for case in cases:
            res = await self.service.search_async(case.query)
            results.append(res)
            tokens += res["metrics"]["token_cost"]
        return results, tokens

    def run(self) -> dict[str, Any]:
        """执行两轮评测：第1轮冷缓存(无缓存成本)，第2轮热缓存(有缓存成本)。"""
        cases = self.load_golden()
        t0 = time.perf_counter()
        cold_results, cold_tokens = asyncio.run(self._eval_round(cases))
        cold_sec = time.perf_counter() - t0
        t0 = time.perf_counter()
        warm_results, warm_tokens = asyncio.run(self._eval_round(cases))
        warm_sec = time.perf_counter() - t0
        cold = self.metrics(cases, cold_results)
        warm = self.metrics(cases, warm_results)
        reduction = (cold_tokens - warm_tokens) / max(cold_tokens, 1)
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "data_source": "教学演示数据集（金测集为本地生成，指标为本机真实计算）",
            "commit_sha": self.service.commit_sha,
            "baseline": {"hit_at_3": 0.78, "source": "引用工单02基线（非本机实测）"},
            "cold": {**cold, "token_cost": cold_tokens,
                     "elapsed_sec": round(cold_sec, 2), "cache_hit_rate": 0.0},
            "warm": {**warm, "token_cost": warm_tokens,
                     "elapsed_sec": round(warm_sec, 2),
                     "cache_hit_rate": round(self.service.cache.hit_rate(), 4)},
            "hard_gate": {
                "hit_at_3_target": 0.917,
                "hit_at_3_actual": warm["hit_at_3"],
                "hit_at_3_pass": warm["hit_at_3"] >= 0.917,
                "cost_reduction_target": 0.15,
                "cost_reduction_actual": round(reduction, 4),
                "cost_reduction_pass": reduction >= 0.15},
            "latency": self.service.retriever.latency_stats(),
            "embedding_cost": self.service.retriever.embedding_cost(
                [c.query for c in cases]),
        }

    # ------------------------------------------------------------------
    def recheck_badcases(self) -> list[dict[str, Any]]:
        """20+ Badcase 逐条复测，生成修复前/后对照。"""
        if not self.badcases_path or not self.badcases_path.exists():
            return []
        out = []
        with self.badcases_path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                d = json.loads(line)
                res = self.service.search(d["query"])
                after = [x["chunk_id"] for x in res["top3"]]
                fixed = d["expected_chunk"] in after
                out.append({"case_id": d["case_id"], "query": d["query"],
                            "before_top1": d.get("before_top1", ""),
                            "after_top3": after[:3],
                            "expected_chunk": d["expected_chunk"],
                            "fixed": fixed, "commit_sha": self.service.commit_sha})
        return out

    # ------------------------------------------------------------------
    def save_report(self, report: dict[str, Any]) -> Path:
        """写入评测报告 JSON（配置与结果同 Commit 关联）。"""
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        with self.report_path.open("w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        return self.report_path


__all__ = ["RAGEvaluator", "GoldenCase"]
