# -*- coding: utf-8 -*-
"""工业增强混合检索服务（工单 03-2）。

链路：黑话改写 → Dense + BM25 并发召回 → RRF 融合 → Reranker 精排 → Top-3
附加能力：
* 查询缓存（键含配置版本，配置变更自动失效）；
* p50 / p95 时延、Embedding Token 成本统计；
* Parent-Child 命中后回溯父块，补齐上下文；
* Reranker 故障自动降级并标记 ``reranker_status``。
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any, Dict, List

import numpy as np

from src.core.config import get_settings
from src.core.models import RetrievedChunk
from src.core.storage import TTLCache
from src.knowledge.embedder import Embedder
from src.knowledge.vector_store import VectorStore
from src.retrieval.bm25 import BM25Index
from src.retrieval.reranker import RerankerService
from src.retrieval.rrf import RRFFusion
from src.retrieval.semantic_cache import SemanticCache
from src.retrieval.slang import SlangNormalizer


class HybridRetriever:
    """混合检索器（可指定切块方案，便于对照实验）。"""

    def __init__(self, scheme: str = "anchor", config_path: str | None = None,
                 enable_rerank: bool = True, enable_cache: bool = True) -> None:
        self.settings = get_settings(config_path)
        cfg = self.settings.section("retrieval")
        self.scheme = scheme
        self.enable_rerank = enable_rerank
        self.enable_cache = enable_cache
        self.config_version = str(cfg.get("config_version", "v1"))
        index_dir = self.settings.paths["index_dir"] / scheme
        self.store = VectorStore(index_dir, dim=self.settings.get("embedding.dim", 1024))
        self.embedder = Embedder(self.settings.section("embedding"),
                                 index_dir / "embedding_cache.npz")
        self.bm25 = BM25Index()
        self.bm25.build(self.store.all_chunks())
        self.normalizer = SlangNormalizer(
            cfg.get("slang", {}), cache_ttl=int(cfg.get("cache_ttl_seconds", 600)),
            config_version=self.config_version,
        )
        self.rrf = RRFFusion(k=int(cfg.get("rrf_k", 60)))
        self.reranker = RerankerService(cfg.get("reranker", {})) if enable_rerank else None
        self.cache = TTLCache(ttl_seconds=int(cfg.get("cache_ttl_seconds", 600)),
                              version=f"{self.config_version}:{scheme}")
        # L2 语义缓存：覆盖同义改写，阈值与 TTL 可通过配置覆盖
        self.semantic_cache = SemanticCache(
            threshold=float(cfg.get("semantic_cache_threshold", 0.82)),
            ttl_seconds=int(cfg.get("semantic_cache_ttl_seconds", 600)),
            version=f"{self.config_version}:{scheme}")
        self.dense_top_k = int(cfg.get("dense_top_k", 20))
        self.bm25_top_k = int(cfg.get("bm25_top_k", 20))
        self._latencies: List[Dict[str, float]] = []

    # ------------------------------------------------------------------
    def _dense(self, text: str) -> tuple[List, float]:
        t0 = time.perf_counter()
        vec = self.embedder.encode_query(text)
        results = self.store.search(vec, top_k=self.dense_top_k)
        return results, (time.perf_counter() - t0) * 1000

    def _sparse(self, text: str) -> tuple[List, float]:
        t0 = time.perf_counter()
        results = self.bm25.search(text, top_k=self.bm25_top_k)
        return results, (time.perf_counter() - t0) * 1000

    # ------------------------------------------------------------------
    async def retrieve(self, query: str, top_k: int = 3, use_cache: bool | None = None) -> Dict[str, Any]:
        """异步检索入口，返回结果、耗时、召回明细与降级状态。"""
        use_cache = self.enable_cache if use_cache is None else use_cache
        t_start = time.perf_counter()
        norm = self.normalizer.rewrite(query)
        search_query = norm["normalized_query"]
        cache_key = hashlib.sha1(f"{self.scheme}:{search_query}".encode("utf-8")).hexdigest()
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                cached = dict(cached)
                cached["cache_hit"] = True
                cached["cache_type"] = "exact"
                cached["total_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
                return cached
            # L2：语义缓存（同义改写），命中后跳过 Dense/BM25/Rerank
            semantic = self.semantic_cache.get(search_query)
            if semantic is not None:
                payload = dict(semantic["value"])
                payload.update({
                    "cache_hit": True, "cache_type": "semantic",
                    "cache_similarity": semantic["similarity"],
                    "total_ms": round((time.perf_counter() - t_start) * 1000, 2),
                })
                return payload

        (dense, dense_ms), (sparse, sparse_ms) = await asyncio.gather(
            asyncio.to_thread(self._dense, search_query),
            asyncio.to_thread(self._sparse, search_query),
        )

        fused = self.rrf.fuse(dense, sparse, norm["entities"]["fault_codes"])
        status = "skipped"
        if self.reranker is not None:
            ordered, status = await asyncio.to_thread(self.reranker.rerank, search_query, fused)
        else:
            ordered = fused
        results = ordered[:top_k]

        payload_results = [self._expand(r) for r in results]
        total_ms = (time.perf_counter() - t_start) * 1000
        payload = {
            "query": query,
            "normalized_query": search_query,
            "entities": norm["entities"],
            "matched_slang": norm["matched_slang"],
            "injection_hits": norm["injection_hits"],
            "results": payload_results,
            "scheme": self.scheme,
            "dense_ms": round(dense_ms, 2),
            "bm25_ms": round(sparse_ms, 2),
            "total_ms": round(total_ms, 2),
            "reranker_status": status,
            "config_version": self.config_version,
            "cache_hit": False,
            "cache_type": "none",
            "embedding_backend": self.embedder.backend,
            "embedding_tokens": len(search_query),
            "dense_returns": len(dense),
            "bm25_returns": len(sparse),
        }
        self._latencies.append({"dense_ms": dense_ms, "bm25_ms": sparse_ms, "total_ms": total_ms})
        if use_cache:
            self.cache.set(cache_key, payload)
            self.semantic_cache.set(search_query, payload)
        return payload

    # ------------------------------------------------------------------
    def _expand(self, item: RetrievedChunk) -> Dict[str, Any]:
        """结果展开：Parent-Child 方案回溯父块；统一序列化。"""
        data = item.to_dict()
        if self.scheme == "parent_child" and item.chunk.parent_id:
            parent = self.store.chunks.get(f"{item.chunk.parent_id}@{item.chunk.version}")
            data["parent_text"] = parent.text if parent else ""
        else:
            data["parent_text"] = ""
        return data

    def latency_stats(self) -> Dict[str, float]:
        if not self._latencies:
            return {}
        total = np.array([x["total_ms"] for x in self._latencies])
        dense = np.array([x["dense_ms"] for x in self._latencies])
        return {
            "requests": len(total),
            "total_p50_ms": round(float(np.percentile(total, 50)), 2),
            "total_p95_ms": round(float(np.percentile(total, 95)), 2),
            "dense_p50_ms": round(float(np.percentile(dense, 50)), 2),
            "dense_p95_ms": round(float(np.percentile(dense, 95)), 2),
        }

    def stats(self) -> Dict[str, Any]:
        return {
            "scheme": self.scheme,
            "index_backend": self.store.backend,
            "chunks": len(self.store.order),
            "embedding": self.embedder.cost_report(),
            "reranker": self.reranker.stats() if self.reranker else {"backend": "disabled"},
            "cache": self.cache.stats(),
            "semantic_cache": self.semantic_cache.stats(),
            "rrf": self.rrf.stats(),
            "latency": self.latency_stats(),
        }
