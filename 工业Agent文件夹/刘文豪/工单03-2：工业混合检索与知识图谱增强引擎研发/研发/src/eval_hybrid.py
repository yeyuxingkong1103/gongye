"""工单5（03-2）—— 混合检索评测与 Badcase 修复对比。

对比工单02 Dense-only 基线与本工单增强检索：Hit@3/Recall@3/MRR、缺陷归类、
20+ Badcase 修复前后对照、有/无缓存成本对比。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, p)

from farmind.golden import Evaluator, GoldenBuilder          # noqa: E402
from farmind.loader import KbLoader                          # noqa: E402
from farmind.store import VectorStore                        # noqa: E402
from farmind.text import FixedChunker                        # noqa: E402
from hybrid_retriever import HybridRetriever                 # noqa: E402


class HybridEvaluator:
    """增强检索评测器。"""

    def __init__(self) -> None:
        self.out = ROOT / "outputs" / "工单05"
        self.out.mkdir(parents=True, exist_ok=True)
        self.hybrid = HybridRetriever().build()
        self.baseline_store = VectorStore()
        fixed = []
        for d in KbLoader().load():
            fixed.extend(FixedChunker().chunk_document(d))
        self.baseline_store.upsert(fixed)

    def baseline_retrieve(self, query: str, k: int):
        return [c for c, _ in self.baseline_store.search(query, top_k=k)]

    def hybrid_retrieve(self, query: str, k: int):
        return self.hybrid.retrieve_sync(query, top_k=k).chunks()

    def run(self) -> dict:
        samples = GoldenBuilder().build_all()
        sample_map = {s["test_id"]: s for s in samples}
        ev = Evaluator(top_k=3)

        baseline = ev.evaluate(samples, self.baseline_retrieve)
        hybrid = ev.evaluate(samples, self.hybrid_retrieve)

        # Badcase 修复前后对照
        failures = [d for d in baseline["details"] if not d["hit"]]
        fixed_cases = []
        for d in failures:
            sample = sample_map[d["test_id"]]
            chunks = self.hybrid_retrieve(sample["query"], 3)
            fixed = Evaluator._hit_index(chunks, sample) >= 0
            fixed_cases.append({
                "test_id": d["test_id"], "query": sample["query"],
                "defect_before": d["defect"], "fixed_after": fixed,
                "before_top": d["top_sources"], "after_top": [c.source for c in chunks],
            })
        n_fixed = sum(1 for x in fixed_cases if x["fixed_after"])

        # 有/无缓存成本对比
        no_cache = self._run_with_cache(samples, use_cache=False)
        with_cache = self._run_with_cache(samples, use_cache=True)

        summary = {
            "工单": "工单5（03-2）", "sample_count": len(samples),
            "baseline": {k: baseline[k] for k in ["hit_at_3", "recall_at_3", "mrr", "defect_distribution"]},
            "hybrid": {k: hybrid[k] for k in ["hit_at_3", "recall_at_3", "mrr", "defect_distribution"]},
            "improvement_pt": round((hybrid["hit_at_3"] - baseline["hit_at_3"]) * 100, 2),
            "badcase": {"total": len(failures), "fixed": n_fixed,
                        "fix_rate": round(n_fixed / len(failures), 4) if failures else 0.0,
                        "details": fixed_cases},
            "cache": {"no_cache": no_cache, "with_cache": with_cache},
            "retriever_cost": self.hybrid.cost_report(),
        }
        (self.out / "hybrid_eval.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        with (self.out / "hybrid_eval_details.jsonl").open("w", encoding="utf-8") as f:
            for d in hybrid["details"]:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        return summary

    def _run_with_cache(self, samples: List[dict], use_cache: bool) -> dict:
        """跑一遍样本，统计平均时延与缓存命中。"""
        self.hybrid.cache = type(self.hybrid.cache)()  # 重置缓存以隔离两组
        self.hybrid.rewriter.cache = self.hybrid.cache
        latencies = []
        for s in samples:
            res = self.hybrid.retrieve_sync(s["query"], top_k=3, use_cache=use_cache)
            latencies.append(res.latency_ms)
        avg = sum(latencies) / len(latencies) if latencies else 0.0
        return {"avg_latency_ms": round(avg, 2),
                "cache_stats": self.hybrid.rewriter.cache_stats()}


if __name__ == "__main__":
    result = HybridEvaluator().run()
    print(json.dumps({k: result[k] for k in
                      ["baseline", "hybrid", "improvement_pt", "badcase", "cache"]},
                     ensure_ascii=False, indent=2)[:2000])
