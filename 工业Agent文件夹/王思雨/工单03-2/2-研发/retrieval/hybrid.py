"""混合检索编排器（工单02 基线 / 工单03-2 工业增强 / GraphRAG）。

按 configs/retrieval/{name}.yaml 配置装配：改写 → Dense/BM25 → RRF → Reranker → 图谱增强 → 缓存。
输出统一 RetrievalResult（证据、trace、成本、状态标记），供 Agent 与评测消费。
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from industrial_diag.config import settings
from industrial_diag.kb.embedder import get_embedder
from industrial_diag.kb.graph import get_graph
from industrial_diag.kb.vector_store import get_vector_store
from industrial_diag.retrieval.bm25 import BM25Retriever, _query_codes
from industrial_diag.retrieval.cache import get_cache
from industrial_diag.retrieval.dense import DenseRetriever
from industrial_diag.retrieval.query_rewrite import get_rewriter, rewrite_batch
from industrial_diag.retrieval.reranker import Reranker
from industrial_diag.retrieval.rrf import rrf_fuse
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)


@dataclass
class RetrievalResult:
    query: str
    rewritten_query: str
    evidence: list[dict] = field(default_factory=list)
    graph_evidence: dict | None = None
    trace: dict = field(default_factory=dict)
    cache_hit: bool = False
    estimated_tokens: int = 0
    estimated_cost: float = 0.0
    status: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "query": self.query, "rewritten_query": self.rewritten_query,
            "evidence": self.evidence, "graph_evidence": self.graph_evidence,
            "trace": self.trace, "cache_hit": self.cache_hit,
            "estimated_tokens": self.estimated_tokens, "estimated_cost": self.estimated_cost,
            "status": self.status,
        }


class HybridRetriever:
    def __init__(self, config_name: str = "hybrid") -> None:
        self.config_name = config_name
        self.cfg = settings.retrieval_config(config_name)
        self.rcfg = self.cfg.get("retrieval", {})   # dense/bm25/rrf/reranker/graph/query_rewrite 均嵌套于此
        self.version = self.cfg.get("version", config_name)
        self.vs = get_vector_store()
        self.embedder = get_embedder()
        self.dense_strategy = self._dense_strategy()
        self.dense = DenseRetriever(strategy=self.dense_strategy, vs=self.vs,
                                    top_k=self.rcfg.get("dense", {}).get("top_k", 20))
        # BM25 索引：在 child + anchor 块上建（混合检索用）；基线固定策略上单独建
        bm25_chunks = self.vs.all_chunks(strategy="child") + self.vs.all_chunks(strategy="anchor")
        if not bm25_chunks:
            bm25_chunks = self.vs.all_chunks()
        self.bm25 = BM25Retriever(bm25_chunks, exact_code_boost=self.rcfg.get("bm25", {}).get("exact_code_boost", 5.0))
        rerank_cfg = self.rcfg.get("reranker", {})
        self.reranker = Reranker(model=rerank_cfg.get("model", "BAAI/bge-reranker-large"),
                                 timeout=rerank_cfg.get("timeout", 3),
                                 max_retries=rerank_cfg.get("max_retries", 2),
                                 fallback_to_rrf=rerank_cfg.get("fallback_to_rrf", True),
                                 max_text_len=rerank_cfg.get("max_text_len", 512)) if rerank_cfg.get("enabled") else None
        self.cache = get_cache(self.version) if self.cfg.get("cache", {}).get("enabled") else None
        self.graph = get_graph() if self.rcfg.get("graph", {}).get("enabled") else None
        self.rewriter = get_rewriter()

    def _dense_strategy(self) -> str:
        if self.config_name == "baseline":
            return "fixed"
        return "parent_child"

    # ---------- 主检索 ----------
    async def retrieve(self, query: str, top_k: int = 3) -> RetrievalResult:
        t0 = time.perf_counter()
        status: dict[str, Any] = {"config": self.config_name, "version": self.version}
        # 1. 缓存
        if self.cache:
            cached, hit = await self.cache.lookup(query)
            if hit and cached:
                # 缓存命中：证据直接复用，但 LLM 输入 token/成本应大幅下降（不再重排、不再送 LLM）
                hit_overhead_tokens = 64  # 仅缓存查找 + query 嵌入的估算开销
                hit_cost = hit_overhead_tokens / 1000 * settings.llm.get("cost_per_1k_input", 0.0007)
                return RetrievalResult(**{**cached, "cache_hit": True,
                                          "estimated_tokens": hit_overhead_tokens,
                                          "estimated_cost": round(hit_cost, 6),
                                          "status": {**status, "cache": "hit"}})
            status["cache"] = "miss"

        # 2. 改写
        rewritten = query
        if self.rcfg.get("query_rewrite", {}).get("enabled"):
            rewritten = (await rewrite_batch([query]))[0]
            status["rewritten_query"] = rewritten
            status["black_slang_mapped"] = self.rewriter.last_mapped

        # 3. 多路召回
        dense_hits: list[dict] = []
        if self.rcfg.get("dense", {}).get("enabled"):
            dense_hits = self.dense.search(rewritten, top_k=self.rcfg.get("dense", {}).get("top_k", 20))
            status["dense_count"] = len(dense_hits)
        bm25_hits: list[dict] = []
        if self.rcfg.get("bm25", {}).get("enabled"):
            bm25_hits = self.bm25.search(rewritten, top_k=self.rcfg.get("bm25", {}).get("top_k", 20))
            status["bm25_count"] = len(bm25_hits)

        # 4. 融合（top_k 送 reranker 的候选池，必须读配置：CPU 下 8 对 ~6s，40 对会超时）
        if self.rcfg.get("rrf", {}).get("enabled") and (dense_hits or bm25_hits):
            fused = rrf_fuse([dense_hits, bm25_hits], k=self.rcfg.get("rrf", {}).get("k", 60),
                             top_k=self.rcfg.get("rrf", {}).get("top_k", 40))
            status["fusion"] = "rrf"
        elif dense_hits:
            fused = dense_hits
            status["fusion"] = "dense_only"
        else:
            fused = bm25_hits
            status["fusion"] = "bm25_only"

        # 5. 重排
        final = fused
        rerank_status = "disabled"
        if self.reranker and fused:
            final, rerank_status = await self.reranker.rerank(rewritten, fused, top_k=top_k)
        else:
            final = fused[:top_k]
        status["reranker_status"] = rerank_status

        # 6. 图谱增强
        graph_evidence = None
        if self.graph:
            codes = _query_codes(rewritten)
            if codes:
                graph_evidence = self.graph.query_fault(codes[0])
                status["graph_queried"] = codes[0]
                # 图谱证据要求：若启用且无证据则标记
                status["graph_evidence_required"] = self.cfg.get("graph", {}).get("evidence_required", True)

        evidence = self._format_evidence(final)
        est_tokens = sum(len(e["text"]) for e in evidence) // 2 + 200
        est_cost = est_tokens / 1000 * settings.llm.get("cost_per_1k_input", 0.0007)
        result = RetrievalResult(
            query=query, rewritten_query=rewritten, evidence=evidence,
            graph_evidence=graph_evidence,
            trace={"latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                   "dense_top": dense_hits[:3], "bm25_top": bm25_hits[:3]},
            estimated_tokens=est_tokens, estimated_cost=round(est_cost, 6),
            status=status,
        )
        if self.cache:
            await self.cache.store(query, result.to_dict())
        return result

    @staticmethod
    def _format_evidence(hits: list[dict]) -> list[dict]:
        out = []
        for i, h in enumerate(hits):
            c = h["chunk"]
            out.append({
                "rank": i + 1,
                "text": c.get("text", ""),
                "parent_context": c.get("parent_text", ""),
                "source_file": c.get("source_file"),
                "section": c.get("section"),
                "category": c.get("category"),
                "page": c.get("page"),
                "fault_codes": c.get("fault_codes", []),
                "components": c.get("components", []),
                "spares": c.get("spares", []),
                "entity_id": c.get("entity_id"),
                "score": round(h.get("score", 0.0), 4),
                "strategy": c.get("strategy"),
                "chunk_id": c.get("chunk_id"),
            })
        return out

    def retrieve_sync(self, query: str, top_k: int = 3) -> RetrievalResult:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # 已在事件循环中：创建新循环运行
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    return ex.submit(asyncio.run, self.retrieve(query, top_k)).result()
        except RuntimeError:
            pass
        return asyncio.run(self.retrieve(query, top_k))
