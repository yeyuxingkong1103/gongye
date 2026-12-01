# -*- coding: utf-8 -*-
"""检索效果评测：三种切块方案 Hit@3 / MRR 对比 + 混合检索增益。

输出：
* storage/eval_retrieval_report.json（完整指标）
* storage/eval_failures.jsonl（未命中样本，供 Badcase 治理）
* docs/eval_retrieval.md（可读报告，自动生成）
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, List

import jieba
import numpy as np

from src.core.config import get_settings
from src.knowledge.embedder import Embedder
from src.knowledge.vector_store import VectorStore
from src.retrieval.hybrid import HybridRetriever

STOPWORDS = {"案例", "故障", "处理", "排查", "怎么", "什么", "原因", "以及", "进行"}


class RetrievalEvaluator:
    """检索评测器。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.golden = [json.loads(line) for line in
                       self.settings.paths["golden_file"].read_text(encoding="utf-8").splitlines()
                       if line.strip()]
        self.embedder = Embedder(self.settings.section("embedding"),
                                 self.settings.paths["index_dir"] / "embedding_cache.npz")
        self._token_cache: Dict[str, List[str]] = {}

    # ------------------------------------------------------------------
    @staticmethod
    def _key_tokens(text: str) -> List[str]:
        tokens = [t for t in jieba.lcut(re.sub(r"[｜|：:，,。！？]", " ", text))
                  if len(t) >= 2 and t not in STOPWORDS]
        return tokens

    def match(self, item: Dict[str, Any], sample: Dict[str, Any]) -> bool:
        """判定命中：故障码精确 > 关键词覆盖 > 章节关键词覆盖。"""
        text = item.get("text") or ""
        upper = text.upper()
        code = (sample.get("expected_fault_code") or "").upper()
        if code and code in upper:
            return True
        keywords = sample.get("expected_keywords") or []
        if keywords:
            hits = sum(1 for k in keywords if k.upper() in upper)
            if hits >= max(1, math.ceil(len(keywords) * 0.5)):
                return True
        section = sample.get("expected_section") or ""
        if section:
            if section[:12] in (item.get("section") or ""):
                return True
            tokens = self._token_cache.setdefault(section, self._key_tokens(section))
            if len(tokens) >= 3:
                covered = sum(1 for t in tokens if t in text)
                if covered / len(tokens) >= 0.75:
                    return True
        return False

    # ------------------------------------------------------------------
    @staticmethod
    def _metrics(hits: List[bool], ranks: List[float], latencies: List[float]) -> Dict[str, Any]:
        n = len(hits) or 1
        lat = np.array(latencies) if latencies else np.array([0.0])
        return {
            "samples": len(hits),
            "hit@3": round(sum(hits) / n, 4),
            "mrr@10": round(sum(ranks) / n, 4),
            "p50_ms": round(float(np.percentile(lat, 50)), 2),
            "p95_ms": round(float(np.percentile(lat, 95)), 2),
        }

    # ------------------------------------------------------------------
    def eval_dense_only(self, scheme: str, vectors: np.ndarray) -> Dict[str, Any]:
        """单路 Dense 召回（控制变量：只比较切块方案）。"""
        store = VectorStore(self.settings.paths["index_dir"] / scheme,
                            dim=self.settings.get("embedding.dim", 768))
        hits, ranks, latencies, failures = [], [], [], []
        for sample, vec in zip(self.golden, vectors):
            t0 = time.perf_counter()
            results = store.search(vec, top_k=10)
            latencies.append((time.perf_counter() - t0) * 1000)
            rank = 0
            for idx, (chunk, _) in enumerate(results, start=1):
                if self.match(chunk.to_dict(), sample):
                    rank = idx
                    break
            hits.append(rank > 0 and rank <= 3)
            ranks.append(1.0 / rank if rank else 0.0)
            if not (rank and rank <= 3):
                failures.append({"id": sample["id"], "query": sample["query"],
                                 "type": sample["type"], "scheme": scheme,
                                 "expected": sample.get("expected_section"),
                                 "top3": [{"source": c.source, "section": c.section}
                                          for c, _ in results[:3]]})
        return {**self._metrics(hits, ranks, latencies),
                "index_backend": store.backend, "failures": failures,
                "by_type": self._by_type(hits)}

    def _by_type(self, hits: List[bool]) -> Dict[str, Any]:
        """按问题类型拆分命中率，定位薄弱场景。"""
        buckets: Dict[str, List[int]] = {}
        for sample, hit in zip(self.golden, hits):
            bucket = buckets.setdefault(sample["type"], [0, 0])
            bucket[0] += 1 if hit else 0
            bucket[1] += 1
        return {k: {"samples": v[1], "hit@3": round(v[0] / v[1], 4)}
                for k, v in buckets.items()}

    # ------------------------------------------------------------------
    async def eval_hybrid(self) -> Dict[str, Any]:
        """Dense+BM25+RRF（+Reranker）完整链路。"""
        retriever = HybridRetriever("anchor", enable_rerank=True)
        hits, ranks, latencies, failures = [], [], [], []
        for sample in self.golden:
            out = await retriever.retrieve(sample["query"], top_k=3, use_cache=False)
            latencies.append(out["total_ms"])
            rank = 0
            # 召回排序取 Top-10（reranker 只排了前 N，但结果已完整返回排序）
            all_results = out["results"]
            for idx, item in enumerate(all_results, start=1):
                if self.match(item, sample):
                    rank = idx
                    break
            hits.append(rank > 0 and rank <= 3)
            ranks.append(1.0 / rank if rank else 0.0)
            if not (rank and rank <= 3):
                failures.append({"id": sample["id"], "query": sample["query"],
                                 "type": sample["type"], "scheme": "anchor_hybrid",
                                 "expected": sample.get("expected_section"),
                                 "top3": [{"source": x["source"], "section": x["section"]}
                                          for x in all_results[:3]]})
        metrics = self._metrics(hits, ranks, latencies)
        metrics.update({
            "reranker": retriever.reranker.stats() if retriever.reranker else {"backend": "off"},
            "cache": retriever.cache.stats(),
            "failures": failures,
            "by_type": self._by_type(hits),
        })
        return metrics

    # ------------------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        t0 = time.perf_counter()
        vectors = self.embedder.encode([s["query"] for s in self.golden],
                                       use_query_prefix=True)
        results = {}
        for scheme in ("fixed", "anchor", "parent_child"):
            results[scheme] = self.eval_dense_only(scheme, vectors)
        results["anchor_hybrid"] = asyncio.run(self.eval_hybrid())

        base = results["fixed"]["hit@3"]
        best = results["anchor_hybrid"]["hit@3"]
        report = {
            "dataset": {
                "size": len(self.golden),
                "path": str(self.settings.paths["golden_file"]),
                "note": "模板化生成的初版评测集，需专家复核",
                "types": {t: sum(1 for s in self.golden if s["type"] == t)
                          for t in ("colloquial", "code_or_title", "safety", "table")},
            },
            "embedding_backend": self.embedder.backend,
            "embedding_model": self.settings.get("embedding.model_name"),
            "results": {k: {kk: vv for kk, vv in v.items() if kk != "failures"}
                        for k, v in results.items()},
            "improvement": {
                "baseline_fixed_hit@3": base,
                "optimized_hybrid_hit@3": best,
                "absolute_gain": round(best - base, 4),
                "relative_gain": round((best - base) / base * 100, 2) if base else None,
            },
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        storage = self.settings.paths["storage_dir"]
        (storage / "eval_retrieval_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        with (storage / "eval_failures.jsonl").open("w", encoding="utf-8") as fp:
            for scheme in results:
                for row in results[scheme]["failures"]:
                    fp.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.embedder.save_cache()
        self._write_markdown(report)
        return report

    def _write_markdown(self, report: Dict[str, Any]) -> None:
        lines = [
            "# 检索评测报告（自动生成）", "",
            f"- 数据集：{report['dataset']['size']} 条（{report['dataset']['note']}）",
            f"- 向量模型：{report['embedding_model']}（{report['embedding_backend']}）",
            f"- 生成时间：{report['generated_at']}", "",
            "| 方案 | Hit@3 | MRR@10 | P50(ms) | P95(ms) |", "| --- | --- | --- | --- | --- |",
        ]
        for name, m in report["results"].items():
            lines.append(f"| {name} | {m['hit@3']:.2%} | {m['mrr@10']:.4f} | "
                         f"{m['p50_ms']} | {m['p95_ms']} |")
        imp = report["improvement"]
        lines += [
            "", f"**基线 → 优化**：{imp['baseline_fixed_hit@3']:.2%} → "
            f"{imp['optimized_hybrid_hit@3']:.2%}（绝对提升 {imp['absolute_gain']:.2%}）。",
            "", "> 注：本报告为自动生成结果，评测集为合成初版，需专家复核后作为验收依据。",
        ]
        path = Path("docs") / "eval_retrieval.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    report = RetrievalEvaluator().run()
    print(json.dumps(report["improvement"], ensure_ascii=False, indent=2))
    for name, m in report["results"].items():
        print(f"{name:16s} Hit@3={m['hit@3']:.2%} MRR={m['mrr@10']:.4f} "
              f"P95={m['p95_ms']}ms")
