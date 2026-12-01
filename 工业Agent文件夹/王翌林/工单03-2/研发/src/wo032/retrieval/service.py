# -*- coding: utf-8 -*-
"""统一增强 RAG 服务：改写 → 双路召回 → RRF → 精排 → 图谱增强 → 证据回答。

同时负责：检索缓存（含配置版本，变更即失效）、Token 成本核算、检索明细入库
（MongoDB / 本地同集合语义 JSONL）、供评测与 API 复用的 trace 结构。
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional

from ..common.cache import HotCache
from ..common.config import CONFIG, load_retrieval_config
from ..common.docstore import TraceStore
from ..common.embedding import BaseEmbedder, build_embedder
from ..common.utils import git_sha, now_iso, sha1_text
from ..rewrite.rewriter import QueryRewriter
from .answer_builder import build_answer
from .hybrid import HybridRetriever


class RAGService:
    """增强 RAG 统一门面。"""

    def __init__(self, config_name: str = "hybrid",
                 embedder: Optional[BaseEmbedder] = None,
                 trace_store: Optional[TraceStore] = None) -> None:
        self.cfg = load_retrieval_config(config_name)
        self.config_name = config_name
        self.embedder = embedder or build_embedder()
        self.rewriter = QueryRewriter()
        self.retriever = HybridRetriever(self.cfg, self.embedder)
        self.graph_cfg = self.cfg.get("graph") or {}
        self.graph = None
        if self.graph_cfg.get("enabled"):
            from .graph_enhance import GraphEnhancer  # 惰性导入，纯混合检索分支可独立运行

            self.graph = GraphEnhancer()
        self.cache = HotCache(namespace="retrieval")
        self.trace_store = trace_store or TraceStore()
        self.commit_sha = git_sha(CONFIG.BASE_DIR)
        self._traces: Dict[str, Dict] = {}

    # ---------------- 成本 ----------------
    @staticmethod
    def estimate_cost(tokens: Dict[str, int]) -> Dict:
        rates = CONFIG.COST_PER_1K
        breakdown = {
            "rewrite": round(tokens.get("rewrite", 0) / 1000 * rates["rewrite_input"], 8),
            "embedding": round(tokens.get("embedding", 0) / 1000 * rates["embedding"], 8),
            "rerank": round(tokens.get("rerank", 0) / 1000 * rates["rerank"], 8),
        }
        return {"cny": round(sum(breakdown.values()), 8), "breakdown": breakdown,
                "total_tokens": int(sum(tokens.values()))}

    # ---------------- 主流程 ----------------
    async def answer(self, query: str, top_k: int = 3, use_cache: bool = True,
                     trace_id: str = "") -> Dict:
        started = time.perf_counter()
        trace_id = trace_id or f"TR-{sha1_text(query + now_iso())[:10]}"
        rewrite = self.rewriter.rewrite(query, trace_id)
        cache_payload = {
            "kind": "retrieval", "config_version": self.cfg["config_version"],
            "q": rewrite.normalized_query, "clean_q": rewrite.clean_query,
            "top_k": top_k,
        }
        cached = self.cache.get(cache_payload) if use_cache else None
        result: Dict = {}
        if cached:
            hits = cached["hits"]
            graph_info = cached.get("graph")
            timings = {"total_ms": round((time.perf_counter() - started) * 1000, 2),
                       "cached": 0.0}
            tokens = {"rewrite": 0, "embedding": 0, "rerank": 0}
            reranker_status = "cached"
            candidates: List[Dict] = []
            self.cache.add_saved_tokens(cached.get("tokens_total", 0))
            from_cache = True
        else:
            result = await self.retriever.retrieve(rewrite.normalized_query,
                                                   rewrite.entities, top_k=top_k)
            hits = result["hits"]
            graph_info = None
            graph_applied = False
            if self.graph is not None and hits:
                weight = float(self.graph_cfg.get("weight", 0.15))
                boosted = self.graph.boost(hits, rewrite.entities, weight,
                                           int(self.graph_cfg.get("max_facts", 6)))
                if boosted.get("applied"):
                    hits = boosted["hits"]
                    graph_applied = True
                graph_info = boosted["facts"]
            hits = hits[:top_k]
            timings = dict(result["timings"])
            timings["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
            tokens = {"rewrite": rewrite.llm_tokens, "embedding": result["embedding_tokens"],
                      "rerank": result["rerank_tokens"]}
            reranker_status = result["reranker_status"]
            candidates = result["candidates"]
            if use_cache:
                self.cache.set(cache_payload, {
                    "hits": hits, "graph": graph_info,
                    "tokens_total": sum(tokens.values()),
                })
            from_cache = False

        cost = self.estimate_cost(tokens)
        graph_block = graph_info if isinstance(graph_info, dict) else {"found": False}
        answer = build_answer(rewrite.to_dict(), hits, graph_block,
                              bool(graph_block.get("found")))
        trace = {
            "trace_id": trace_id, "query": query, "clean_query": rewrite.clean_query,
            "normalized_query": rewrite.normalized_query,
            "entities": rewrite.entities, "candidates": rewrite.candidates,
            "injections": rewrite.injections, "from_cache": from_cache,
            "hits": [self._slim_hit(h) for h in hits],
            "channels": {
                "dense": [self._slim_hit(h) for h in result.get("dense_hits", [])[:20]],
                "bm25": [self._slim_hit(h) for h in result.get("bm25_hits", [])[:20]],
            },
            "rrf_top": [self._slim_hit(h) for h in candidates],
            "reranker_status": reranker_status,
            "route": result.get("route", {}),
            "timings": timings, "tokens": tokens, "cost": cost,
            "config_version": self.cfg["config_version"],
            "commit_sha": self.commit_sha, "created_at": now_iso(),
        }
        self._traces[trace_id] = trace
        return {
            "trace_id": trace_id, "query": query, "from_cache": from_cache,
            "rewrite": rewrite.to_dict(), "hits": hits, "graph": graph_block,
            "answer": answer, "timings": timings, "tokens": tokens, "cost": cost,
            "reranker_status": reranker_status, "config_version": self.cfg["config_version"],
            "commit_sha": self.commit_sha, "cache_stats": self.cache.stats(),
        }

    @staticmethod
    def _slim_hit(hit: Dict) -> Dict:
        keys = ("chunk_id", "source", "section", "dense_score", "bm25_score", "rrf_score",
                "rerank_score", "combined_score", "query_coverage", "graph_bonus",
                "final_score", "graph_codes")
        slim = {k: hit.get(k) for k in keys if hit.get(k) is not None}
        slim["text"] = (hit.get("text") or "")[:240]
        slim["entity_id"] = hit.get("entity_id")
        slim["fault_codes"] = hit.get("fault_codes")
        return slim

    # ---------------- 查询与运维 ----------------
    def get_trace(self, trace_id: str) -> Optional[Dict]:
        return self._traces.get(trace_id)

    def persist_traces(self, collection: str = "retrieval_traces") -> int:
        rows = list(self._traces.values())
        self._traces = {}
        return self.trace_store.insert_many(collection, rows)

    def metrics(self) -> Dict:
        index_stats = self.retriever.index_stats()
        return {
            "config": {"name": self.config_name, "version": self.cfg["config_version"],
                       "commit_sha": self.commit_sha},
            "index": index_stats,
            "graph": {"enabled": self.graph is not None,
                      "nodes": self.graph.graph.number_of_nodes() if self.graph else 0,
                      "edges": self.graph.graph.number_of_edges() if self.graph else 0,
                      "backend": self.graph.backend if self.graph else "disabled"},
            "cache": {"retrieval": self.cache.stats(), "rewrite": self.rewriter.cache.stats()},
            "storage": self.trace_store.meta(),
            "traces_in_memory": len(self._traces),
        }
