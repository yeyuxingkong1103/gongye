# -*- coding: utf-8 -*-
"""Golden Test Set 自动评测：Dense-only 基线 vs 混合检索 vs 图谱增强。

判定口径与 03-1 保持一致：
* Top-3 中必须出现 ``expected_doc``（或 acceptable_docs）；
* 且某一条 Top-3 切片文本/章节命中的 ``key_entities`` 数 ≥ match_threshold。
另统计 Recall@3（实体覆盖率）、MRR、失败归因（召回层/重排层/输入安全层）。
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from ..common.config import CONFIG, load_retrieval_config
from ..common.embedding import BaseEmbedder, build_embedder
from ..common.utils import git_sha, now_iso, read_jsonl
from ..retrieval.dense import DenseIndex
from ..retrieval.service import RAGService


def norm(text: str) -> str:
    return (text or "").replace(" ", "").lower()


class GoldenEvaluator:
    """同一测试集上的检索效果评测器。"""

    def __init__(self, embedder: Optional[BaseEmbedder] = None,
                 golden_path=None) -> None:
        self.embedder = embedder or build_embedder()
        self.records = read_jsonl(golden_path or CONFIG.GOLDEN_SET)
        self._dense_cache: Dict[str, DenseIndex] = {}

    # ---------------- 判定 ----------------
    @staticmethod
    def judge(record: Dict, hits: List[Dict]) -> Tuple[bool, List[str], int]:
        gt = record.get("ground_truth", {})
        acceptable = set(gt.get("acceptable_docs") or [gt.get("expected_doc", "")])
        entities = gt.get("key_entities", [])
        threshold = int(record.get("match_threshold", 1))
        same_doc = [h for h in hits if h.get("source") in acceptable]
        if not same_doc:
            return False, [], 0
        best: List[str] = []
        for hit in same_doc:
            text = norm(hit.get("text", "") + " " + str(hit.get("section", "")))
            matched = [e for e in entities if norm(e) in text]
            if len(matched) > len(best):
                best = matched
        recall = len(best) / max(1, len(entities))
        return len(best) >= threshold, best, round(recall, 4)

    @staticmethod
    def rank(record: Dict, hits: List[Dict]) -> int:
        gt = record.get("ground_truth", {})
        acceptable = set(gt.get("acceptable_docs") or [gt.get("expected_doc", "")])
        entities = gt.get("key_entities", [])
        threshold = int(record.get("match_threshold", 1))
        for index, hit in enumerate(hits, start=1):
            if hit.get("source") not in acceptable:
                continue
            text = norm(hit.get("text", "") + " " + str(hit.get("section", "")))
            if len([e for e in entities if norm(e) in text]) >= threshold:
                return index
        return 0

    # ---------------- 基线 ----------------
    def _dense_index(self, strategy: str) -> DenseIndex:
        if strategy not in self._dense_cache:
            self._dense_cache[strategy] = DenseIndex(strategy).load()
        return self._dense_cache[strategy]

    def run_baseline(self, strategy: str = "fixed", top_k: int = 3,
                     limit: Optional[int] = None) -> Dict:
        """工单02口径：原始 Query 直接向量化，Dense-only Top-3。"""
        index = self._dense_index(strategy)
        details, latencies = [], []
        records = self.records[:limit] if limit else self.records
        for record in records:
            start = time.perf_counter()
            qvec = self.embedder.encode_one(record["query"], True)
            hits = index.search(qvec, top_k=top_k)
            latency = round((time.perf_counter() - start) * 1000, 2)
            latencies.append(latency)
            hit, matched, recall = self.judge(record, hits)
            details.append({
                "test_id": record["test_id"], "query": record["query"],
                "category_group": record.get("category_group", "未分组"),
                "hit": hit, "matched_entities": matched, "entity_recall": recall,
                "rank": self.rank(record, hits), "latency_ms": latency,
                "top3": [{"chunk_id": h["chunk_id"], "source": h.get("source"),
                          "section": h.get("section"), "score": h.get("dense_score")}
                         for h in hits],
                "tokens": {"embedding": self.embedder.count_tokens([record["query"]], True)},
                "reranker_status": "disabled",
            })
        return self._summary("baseline", details, latencies,
                             config_version=f"wo032-v1.0-baseline-{strategy}")

    # ---------------- 增强 ----------------
    async def run_pipeline(self, service: RAGService, use_cache: bool = False,
                           limit: Optional[int] = None,
                           warm_only: bool = False) -> Dict:
        records = self.records[:limit] if limit else self.records
        if warm_only:
            for record in records:
                await service.answer(record["query"], use_cache=True)
        details, latencies = [], []
        for record in records:
            start = time.perf_counter()
            result = await service.answer(record["query"], use_cache=use_cache)
            latency = round((time.perf_counter() - start) * 1000, 2)
            latencies.append(latency)
            hits = result["hits"]
            hit, matched, recall = self.judge(record, hits)
            tokens = result["tokens"]
            details.append({
                "test_id": record["test_id"], "query": record["query"],
                "category_group": record.get("category_group", "未分组"),
                "hit": hit, "matched_entities": matched, "entity_recall": recall,
                "rank": self.rank(record, hits), "latency_ms": latency,
                "from_cache": result["from_cache"],
                "reranker_status": result["reranker_status"],
                "normalized_query": result["rewrite"]["normalized_query"],
                "entities": result["rewrite"]["entities"],
                "top3": [{"chunk_id": h["chunk_id"], "source": h.get("source"),
                          "section": h.get("section"),
                          "dense_score": h.get("dense_score"),
                          "bm25_score": h.get("bm25_score"),
                          "rrf_score": h.get("rrf_score"),
                          "rerank_score": h.get("rerank_score"),
                          "graph_bonus": h.get("graph_bonus"),
                          "final_score": h.get("final_score")}
                         for h in hits],
                "tokens": tokens, "cost": result["cost"],
                "timings": result["timings"],
            })
        status = f"wo032-v1.0-{service.config_name}"
        summary = self._summary(service.config_name, details, latencies,
                                config_version=service.cfg["config_version"],
                                commit_sha=service.commit_sha)
        summary["config_version"] = service.cfg["config_version"]
        summary["pipeline"] = status
        return summary

    # ---------------- 汇总 ----------------
    def _summary(self, name: str, details: List[Dict], latencies: List[float],
                 config_version: str = "", commit_sha: str = "") -> Dict:
        total = len(details)
        hits = sum(1 for d in details if d["hit"])
        mrr = sum((1 / d["rank"]) if d["rank"] else 0 for d in details) / max(1, total)
        entity_recall = sum(d["entity_recall"] for d in details) / max(1, total)
        latencies_sorted = sorted(latencies)
        tokens = sum(sum(d.get("tokens", {}).values()) for d in details)
        cost = sum(d.get("cost", {}).get("cny", 0) for d in details)
        status_counts: Dict[str, int] = {}
        for detail in details:
            key = detail.get("reranker_status", "disabled")
            status_counts[key] = status_counts.get(key, 0) + 1
        failures = [d for d in details if not d["hit"]]
        channel_stats: Dict = {}
        timed = [d["timings"] for d in details if d.get("timings")]
        if timed:
            def _vals(key: str) -> List[float]:
                return [float(t.get(key, 0)) for t in timed if key in t]

            def _p(values: List[float], pct: float) -> float:
                if not values:
                    return 0.0
                ordered = sorted(values)
                return round(ordered[min(len(ordered) - 1,
                                         int(round(pct / 100 * (len(ordered) - 1))))], 2)

            for key in ("embed_ms", "dense_ms", "bm25_ms", "dual_wall_ms",
                        "serial_dual_ms", "rerank_ms", "total_ms", "parallel_saved_pct"):
                values = _vals(key)
                if values:
                    channel_stats[key] = {"p50": _p(values, 50), "p95": _p(values, 95),
                                          "mean": round(sum(values) / len(values), 2)}
        return {
            "name": name, "total": total, "hits": hits,
            "hit3": round(hits / max(1, total), 4),
            "recall3_entity": round(entity_recall, 4),
            "mrr": round(mrr, 4),
            "p50_ms": latencies_sorted[len(latencies_sorted) // 2] if latencies_sorted else 0,
            "p95_ms": latencies_sorted[int(0.95 * (len(latencies_sorted) - 1))] if latencies_sorted else 0,
            "tokens_total": int(tokens), "cost_cny": round(cost, 6),
            "reranker_status": status_counts,
            "channel_latency": channel_stats,
            "by_group": self._by_group(details),
            "failures": [{"test_id": d["test_id"], "query": d["query"],
                          "category_group": d["category_group"],
                          "top3_docs": [t["source"] for t in d["top3"]]} for d in failures],
            "config_version": config_version, "commit_sha": commit_sha or git_sha(CONFIG.BASE_DIR),
            "evaluated_at": now_iso(), "details": details,
        }

    @staticmethod
    def _by_group(details: List[Dict]) -> List[Dict]:
        groups: Dict[str, Dict] = {}
        for row in details:
            key = row["category_group"]
            item = groups.setdefault(key, {"group": key, "total": 0, "hits": 0})
            item["total"] += 1
            item["hits"] += int(row["hit"])
        for item in groups.values():
            item["hit3"] = round(item["hits"] / item["total"], 4)
        return sorted(groups.values(), key=lambda x: x["group"])

    @staticmethod
    def classify_failure(detail: Dict, candidate_docs: List[str],
                         index_docs: List[str]) -> str:
        """失败归因：知识缺失 / 召回层 / 重排层 / 输入安全层。"""
        expected = detail.get("expected_doc", "")
        if expected and expected not in index_docs:
            return "知识缺失"
        if expected and expected not in candidate_docs:
            return "召回层"
        return "重排层"
