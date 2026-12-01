# -*- coding: utf-8 -*-
"""
工业混合检索引擎（对应工单 03-2 任务 2/3/4/5）
------------------------------------------------
链路：黑话改写 → Dense + BM25 双路并发召回 → RRF 融合去重 → Reranker 精排
      → Neo4j/本地图谱增强 → Top-3 证据输出。

工程治理：
- Reranker 超时 3s、重试 ≤2，失败自动降级 RRF 并标记 reranker_status=fallback。
- 结果按"Query 哈希 + 配置版本号"缓存，配置升级自动失效。
- 记录 p50/p95、Embedding Token 成本、各路耗时，写入调用方 Trace。
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import statistics
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.llm_client import estimate_tokens
from app.core.storage import HybridCache
from app.knowledge.graph_store import GraphQueryHelper, LocalGraphStore
from app.knowledge.knowledge_base import KnowledgeBase
from app.knowledge.vector_store import SearchHit
from app.retrieval.jargon import IndustrialJargonRewriter, RewriteResult

RRF_WEIGHT_CODE = 0.25  # 精确故障码命中保护权重


@dataclass
class FusionCandidate:
    chunk: Dict[str, Any]
    dense_score: float = 0.0
    bm25_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    dense_rank: Optional[int] = None
    bm25_rank: Optional[int] = None
    graph_boost: float = 0.0
    route: str = "hybrid"

    def to_dict(self) -> Dict[str, Any]:
        meta = self.chunk.get("metadata", {})
        return {
            "chunk_id": self.chunk.get("chunk_id"), "doc_name": self.chunk.get("doc_name"),
            "heading": self.chunk.get("heading"), "content": self.chunk.get("content"),
            "char_len": self.chunk.get("char_len"), "metadata": meta,
            "scores": {
                "dense": round(self.dense_score, 4), "bm25": round(self.bm25_score, 4),
                "rrf": round(self.rrf_score, 4), "rerank": round(self.rerank_score, 4),
                "graph_boost": round(self.graph_boost, 4),
                "final": round(self.rerank_score + self.graph_boost, 4),
            },
            "rank": {"dense": self.dense_rank, "bm25": self.bm25_rank},
            "route": self.route,
        }


class LatencyRecorder:
    """记录检索各阶段耗时，输出 p50/p95。"""

    def __init__(self) -> None:
        self.samples: List[float] = []

    def add(self, ms: float) -> None:
        self.samples.append(ms)
        if len(self.samples) > 500:
            self.samples = self.samples[-500:]

    def summary(self) -> Dict[str, Any]:
        if not self.samples:
            return {"p50_ms": 0, "p95_ms": 0, "count": 0}
        return {"p50_ms": round(statistics.median(self.samples), 1),
                "p95_ms": round(sorted(self.samples)[int(len(self.samples) * 0.95) - 1], 1),
                "avg_ms": round(sum(self.samples) / len(self.samples), 1),
                "count": len(self.samples)}


class RuleReranker:
    """可解释重排器：精排信号 = 故障码精确命中 + 章节匹配 + 安全完整性 + 语义分。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.fail_count = 0

    async def rerank(self, query: str, candidates: List[FusionCandidate],
                     codes: List[str], simulate_failure: bool = False) -> Tuple[List[FusionCandidate], str]:
        """异步精排，带超时与重试；失败降级 RRF。"""
        for attempt in range(self.settings.rerank_retries + 1):
            try:
                if simulate_failure:
                    raise TimeoutError("simulated reranker timeout")
                result = await asyncio.wait_for(
                    asyncio.to_thread(self._score, query, candidates, codes),
                    timeout=self.settings.rerank_timeout)
                return result, "ok"
            except Exception:
                if attempt < self.settings.rerank_retries:
                    await asyncio.sleep(0.05 * (attempt + 1))
                    continue
                self.fail_count += 1
                return candidates, "fallback"
        return candidates, "fallback"

    def _score(self, query: str, candidates: List[FusionCandidate],
               codes: List[str]) -> List[FusionCandidate]:
        query_codes = {c.upper() for c in codes}
        query_terms = set(re.findall(r"[\u4e00-\u9fa5]{2,}", query))
        table_intent = any(k in query for k in ("标准", "阈值", "多少", "库存", "参数", "工具", "规格"))
        doc_intent: List[str] = []
        if "点检" in query:
            doc_intent = ["点检"]
        elif any(k in query for k in ("库存", "备件", "物料", "补货")):
            doc_intent = ["备件"]
        elif any(k in query for k in ("应急", "处置", "触电", "失电", "烧毁", "预案", "报警流程")):
            doc_intent = ["应急", "预案", "演练"]
        elif any(k in query for k in ("案例", "怎么修", "排查", "故障处理")):
            doc_intent = ["案例"]
        for cand in candidates:
            meta = cand.chunk.get("metadata", {})
            heading = cand.chunk.get("heading", "")
            doc_name = cand.chunk.get("doc_name", "")
            text = f"{heading}{cand.chunk.get('content', '')}"
            # 以两路排名为主信号：Dense 权重更高以保持语义基线，BM25 补充精确短码
            dense_rank = cand.dense_rank or 99
            bm25_rank = cand.bm25_rank or 99
            score = 0.65 / dense_rank + 0.35 / bm25_rank
            doc_codes = {str(c).upper() for c in meta.get("fault_codes", [])}
            if query_codes & doc_codes:
                score += 1.2 + RRF_WEIGHT_CODE  # 短码精确命中强保护，解决 ERR04→ERR02 漂移
            overlap = len(query_terms & set(re.findall(r"[\u4e00-\u9fa5]{2,}", heading)))
            score += min(0.4, overlap * 0.12)
            # 表格类问题优先完整表格块（表头+数据未被切断）
            if table_intent and meta.get("table_count", 0) > 0:
                score += 0.35
            # 工业文档类型意图路由：点检/备件/应急/案例四类文档分别加权
            if doc_intent and any(k in doc_name for k in doc_intent):
                score += 0.8
            if cand.chunk.get("category") == "故障案例" and any(
                    k in query for k in ("怎么修", "故障", "报警", "排查")):
                score += 0.2
            if meta.get("has_safety") and any(k in query for k in ("安全", "LOTO", "高压", "拆", "修")):
                score += 0.2
            if len(text) < 30:
                score -= 0.5
            cand.rerank_score = score
        return sorted(candidates, key=lambda c: c.rerank_score, reverse=True)


class HybridRetrievalEngine:
    """增强 RAG 统一入口，供 API、Agent 与评测脚本复用。"""

    def __init__(self, kb: Optional[KnowledgeBase] = None) -> None:
        self.settings = get_settings()
        self.kb = kb or KnowledgeBase.get()
        if not self.kb.ready:
            self.kb.ensure_ready()
        self.rewriter = IndustrialJargonRewriter()
        self.reranker = RuleReranker()
        self.graph_helper = GraphQueryHelper(LocalGraphStore())
        self.cache = HybridCache("retrieval")
        self.latency = LatencyRecorder()
        self._embed_tokens = 0
        self._calls = 0

    async def retrieve(self, query: str, strategy: str = "anchor", top_k: Optional[int] = None,
                       use_cache: Optional[bool] = None,
                       simulate_rerank_failure: bool = False) -> Dict[str, Any]:
        started = time.perf_counter()
        top_k = top_k or self.settings.final_top_k
        use_cache = self.settings.enable_cache if use_cache is None else use_cache
        rewrite = self.rewriter.rewrite(query)
        cache_key = self._cache_key(rewrite.normalized, strategy, top_k)
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                cached["cache_hit"] = True
                cached["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
                self.latency.add(cached["elapsed_ms"])
                return cached

        self._calls += 1
        self._embed_tokens += estimate_tokens(rewrite.normalized)
        # Dense 使用原始 Query 保持语义基线；BM25 使用改写后 Query 补充工业短码
        dense_task = asyncio.to_thread(self.kb.search, query, strategy,
                                       self.settings.dense_top_k, "dense")
        bm25_task = asyncio.to_thread(self.kb.search, rewrite.normalized, strategy,
                                      self.settings.bm25_top_k, "bm25")
        dense_hits, bm25_hits = await asyncio.gather(dense_task, bm25_task)

        fused = self._rrf_fuse(dense_hits, bm25_hits)
        codes = [c for c in rewrite.entities if re.fullmatch(r"(ERR\d{2}|BF|SF/ERR)", str(c).upper())]
        fused, rerank_status = await self.reranker.rerank(
            query, fused, codes, simulate_failure=simulate_rerank_failure)

        graph = self.graph_helper.infer(rewrite.normalized)
        fused = self._apply_graph_boost(fused, graph)
        top = sorted(fused, key=lambda c: c.rerank_score + c.graph_boost, reverse=True)[:top_k]

        elapsed_ms = (time.perf_counter() - started) * 1000
        self.latency.add(elapsed_ms)
        result = {
            "query": query,
            "normalized_query": rewrite.normalized,
            "rewrite": rewrite.to_dict(),
            "strategy": strategy,
            "config_version": self.settings.retrieval_config_version,
            "commit_sha": self.settings.commit_sha,
            "top_k": top_k,
            "results": [c.to_dict() for c in top],
            "candidates": [c.to_dict() for c in fused[:10]],
            "graph": graph,
            "reranker_status": rerank_status,
            "stats": {
                "dense_hits": len(dense_hits), "bm25_hits": len(bm25_hits),
                "fused": len(fused), "embedding_tokens": estimate_tokens(rewrite.normalized),
                "elapsed_ms": round(elapsed_ms, 1),
                "dense_top": dense_hits[0].chunk.get("heading") if dense_hits else None,
                "bm25_top": bm25_hits[0].chunk.get("heading") if bm25_hits else None,
            },
            "latency": self.latency.summary(),
            "cache_hit": False,
        }
        if use_cache:
            self.cache.set(cache_key, result)
        return result

    def _rrf_fuse(self, dense: List[SearchHit], bm25: List[SearchHit]) -> List[FusionCandidate]:
        """RRF：score = Σ 1/(k + rank)，并按 chunk_id 去重合并两路分数。"""
        k = self.settings.rrf_k
        merged: Dict[str, FusionCandidate] = {}
        for hit in dense:
            cid = hit.chunk["chunk_id"]
            merged[cid] = FusionCandidate(chunk=hit.chunk, dense_score=hit.score,
                                          dense_rank=hit.rank,
                                          rrf_score=1.0 / (k + hit.rank))
        for hit in bm25:
            cid = hit.chunk["chunk_id"]
            if cid in merged:
                cand = merged[cid]
                cand.bm25_score = hit.score
                cand.bm25_rank = hit.rank
                cand.rrf_score += 1.0 / (k + hit.rank)
            else:
                merged[cid] = FusionCandidate(chunk=hit.chunk, bm25_score=hit.score,
                                              bm25_rank=hit.rank,
                                              rrf_score=1.0 / (k + hit.rank))
        return sorted(merged.values(), key=lambda c: c.rrf_score, reverse=True)

    def _apply_graph_boost(self, candidates: List[FusionCandidate],
                           graph: Dict[str, Any]) -> List[FusionCandidate]:
        """图谱命中的故障码/章节为对应切片加权，保留图谱路径作为独立证据。"""
        if not graph.get("matched_codes"):
            return candidates
        graph_codes = {str(r.get("fault_code", "")).upper() for r in graph.get("results", [])}
        graph_sections = {str(r.get("source", {}).get("source_section", ""))
                          for r in graph.get("results", []) if r.get("source")}
        for cand in candidates:
            meta = cand.chunk.get("metadata", {})
            doc_codes = {str(c).upper() for c in meta.get("fault_codes", [])}
            if graph_codes & doc_codes:
                cand.graph_boost += 0.35
            if cand.chunk.get("heading") in graph_sections:
                cand.graph_boost += 0.2
        return candidates

    async def retrieve_batch(self, queries: List[str], strategy: str = "anchor",
                             concurrency: int = 6) -> Dict[str, Any]:
        """批量检索（评测用），统计 p50/p95 与缓存命中。"""
        semaphore = asyncio.Semaphore(concurrency)
        started = time.perf_counter()

        async def one(q: str) -> Dict[str, Any]:
            async with semaphore:
                return await self.retrieve(q, strategy=strategy)

        results = await asyncio.gather(*(one(q) for q in queries))
        elapsed = time.perf_counter() - started
        cache_hits = sum(1 for r in results if r.get("cache_hit"))
        return {
            "count": len(queries), "elapsed_s": round(elapsed, 2),
            "concurrency": concurrency, "cache_hits": cache_hits,
            "latency": self.latency.summary(),
            "embedding_tokens": self._embed_tokens,
            "results": results,
        }

    def _cache_key(self, normalized: str, strategy: str, top_k: int) -> str:
        raw = f"{self.settings.retrieval_config_version}|{strategy}|{top_k}|{normalized}"
        return "retrieval:" + hashlib.md5(raw.encode("utf-8")).hexdigest()

    def stats(self) -> Dict[str, Any]:
        return {
            "calls": self._calls, "latency": self.latency.summary(),
            "embedding_tokens": self._embed_tokens,
            "cache": self.cache.snapshot(),
            "reranker_failures": self.reranker.fail_count,
            "rewriter": self.rewriter.stats(),
        }
