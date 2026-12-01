# -*- coding: utf-8 -*-
"""混合检索：Dense + BM25 并发召回 → RRF 融合 → Reranker 精排。"""
from __future__ import annotations

import asyncio
import time
from typing import Dict, List, Optional, Tuple

from ..common.config import CONFIG, load_retrieval_config
from ..common.embedding import BaseEmbedder, build_embedder
from .bm25 import BM25Index
from .dense import DenseIndex
from .reranker import RerankService


class HybridRetriever:
    """双路召回 + RRF + 精排；可退化为 Dense-only 基线。"""

    def __init__(self, config: Dict | None = None,
                 embedder: Optional[BaseEmbedder] = None) -> None:
        self.cfg = config or load_retrieval_config("hybrid")
        self.embedder = embedder or build_embedder()
        self.strategy = self.cfg.get("chunk_strategy", "anchor")
        self.dense = DenseIndex(self.strategy).load()
        bm25_cfg = self.cfg.get("bm25") or {}
        self.bm25 = BM25Index(self.strategy, k1=float(bm25_cfg.get("k1", 1.5)),
                              b=float(bm25_cfg.get("b", 0.75)),
                              code_boost=float(bm25_cfg.get("code_boost", 2.5)),
                              hard_boost=float(bm25_cfg.get("hard_boost", 6.0)),
                              routing=self.cfg.get("routing") or {})
        self._bm25_ready = False
        rerank_cfg = self.cfg.get("rerank") or {}
        self.rerank_enabled = bool(rerank_cfg.get("enabled"))
        self.rerank = RerankService(
            backend=rerank_cfg.get("backend", "auto"),
            timeout_s=rerank_cfg.get("timeout_s", CONFIG.RERANK_TIMEOUT_S),
            retry=rerank_cfg.get("retry", CONFIG.RERANK_RETRY),
            top_n=int(rerank_cfg.get("top_n", 3)),
            entity_protection=bool(rerank_cfg.get("entity_protection", True)),
            max_candidates=int(rerank_cfg.get("max_candidates", 8)),
            max_length=int(rerank_cfg.get("max_length", 128)),
        ) if self.rerank_enabled else None

    # ---------------- 索引 ----------------
    def ensure_index(self) -> None:
        if self._bm25_ready:
            return
        chunks = self.dense.payloads.values()
        self.bm25.build(chunks)
        self._bm25_ready = True

    def index_stats(self) -> Dict:
        self.ensure_index()
        return {"dense": {"strategy": self.strategy, "count": self.dense.count(),
                          "embedder": self.embedder.backend_info()},
                "bm25": self.bm25.stats(), "reranker": getattr(self.rerank, "engine", None).__class__.__name__
                if self.rerank else "disabled"}

    # ---------------- 融合 ----------------
    @staticmethod
    def rrf_fuse(rankings: List[Tuple[str, List[Dict], float]], k: int = 60) -> List[Dict]:
        """RRF：score = Σ weight_i / (k + rank_i)，按 chunk_id 去重。"""
        fused: Dict[str, Dict] = {}
        for name, hits, weight in rankings:
            for rank, hit in enumerate(hits, start=1):
                cid = hit["chunk_id"]
                item = fused.setdefault(cid, dict(hit, rrf_score=0.0, channels={}, channel_ranks={}))
                item["rrf_score"] += weight / (k + rank)
                item["channels"][name] = round(float(hit.get(f"{name}_score", 0.0)), 6)
                item["channel_ranks"][name] = rank
                if name == "dense" and hit.get("dense_score", 0) > item.get("dense_score", -9):
                    item["dense_score"] = hit["dense_score"]
                if name == "bm25" and hit.get("bm25_score", 0) > item.get("bm25_score", -9):
                    item["bm25_score"] = hit["bm25_score"]
        merged = sorted(fused.values(), key=lambda h: -h["rrf_score"])
        for rank, hit in enumerate(merged, start=1):
            hit["rrf_rank"] = rank
            hit["rrf_score"] = round(hit["rrf_score"], 6)
        return merged

    # ---------------- 检索 ----------------
    def _dense_call(self, qvec, k: int) -> Tuple[List[Dict], float]:
        start = time.perf_counter()
        hits = self.dense.search(qvec, top_k=k)
        return hits, round((time.perf_counter() - start) * 1000, 2)

    def _bm25_call(self, query: str, k: int, codes: List[str]) -> Tuple[List[Dict], float]:
        self.ensure_index()
        start = time.perf_counter()
        hits = self.bm25.search(query, top_k=k, fault_codes=codes)
        return hits, round((time.perf_counter() - start) * 1000, 2)

    async def retrieve(self, query: str, entities: Optional[Dict] = None,
                       top_k: int = 3, force_no_cache: bool = False) -> Dict:
        """执行一次完整检索，返回 hits 与各阶段耗时/分数（供 trace 入库）。"""
        entities = entities or {}
        codes = [c.upper() for c in entities.get("fault_codes", [])]
        timings: Dict[str, float] = {}
        t_all = time.perf_counter()

        t_embed = time.perf_counter()
        qvec = await asyncio.to_thread(self.embedder.encode_one, query, True)
        timings["embed_ms"] = round((time.perf_counter() - t_embed) * 1000, 2)
        embed_tokens = self.embedder.count_tokens([query], is_query=True)

        dense_k = int(self.cfg.get("dense_top_k", 20))
        bm25_k = int(self.cfg.get("bm25_top_k", 0))
        dense_hits: List[Dict] = []
        bm25_hits: List[Dict] = []

        if bm25_k > 0:
            self.ensure_index()  # 预热倒排，避免索引构建时间混入并发计时
            t_dual = time.perf_counter()
            (dense_hits, dense_ms), (bm25_hits, bm25_ms) = await asyncio.gather(
                asyncio.to_thread(self._dense_call, qvec, dense_k),
                asyncio.to_thread(self._bm25_call, query, bm25_k, codes),
            )
            timings["dual_wall_ms"] = round((time.perf_counter() - t_dual) * 1000, 2)
            timings["dense_ms"] = dense_ms
            timings["bm25_ms"] = bm25_ms
            serial_dual = dense_ms + bm25_ms
            timings["serial_dual_ms"] = round(serial_dual, 2)
            timings["parallel_saved_pct"] = round(
                (serial_dual - timings["dual_wall_ms"]) / serial_dual * 100, 2) if serial_dual else 0.0
        else:
            t_dense = time.perf_counter()
            dense_hits, timings["dense_ms"] = await asyncio.to_thread(
                self._dense_call, qvec, dense_k)
            del t_dense

        weights = self.cfg.get("rrf_weights") or {"dense": 1.0, "bm25": 1.0}
        t_rrf = time.perf_counter()
        rankings = [("dense", dense_hits, float(weights.get("dense", 1.0)))]
        if bm25_hits:
            rankings.append(("bm25", bm25_hits, float(weights.get("bm25", 1.0))))
        candidates = self.rrf_fuse(rankings, k=int(self.cfg.get("rrf_k", 60)))
        timings["rrf_ms"] = round((time.perf_counter() - t_rrf) * 1000, 2)

        rerank_info = {"status": "disabled", "attempts": 0, "elapsed_ms": 0.0}
        final_hits = candidates[:top_k]
        if self.rerank is not None and candidates:
            t_rerank = time.perf_counter()
            rerank_info = await asyncio.to_thread(self.rerank.rerank, query,
                                                  candidates[:40], codes)
            timings["rerank_ms"] = round((time.perf_counter() - t_rerank) * 1000, 2)
            final_hits = rerank_info["hits"]

        timings["total_ms"] = round((time.perf_counter() - t_all) * 1000, 2)
        # 两阶段文档路由补位：R1、R2 保留精排结果，第 3 位优先给“BM25 文档级最佳切片”
        routing = self.cfg.get("routing") or {}
        route_info: Dict = {}
        if routing.get("enabled") and final_hits:
            routed = await asyncio.to_thread(self.bm25.doc_best_chunks,
                                             query, codes, int(routing.get("top_docs", 5)))
            chosen = [h["chunk_id"] for h in final_hits[:2]]
            sources = {h.get("source") for h in final_hits[:2]}
            slot = next((h for h in routed
                         if h["chunk_id"] not in chosen and h.get("source") not in sources), None)
            if slot is None:
                slot = next((h for h in routed if h["chunk_id"] not in chosen), None)
            if slot is not None:
                slot = dict(slot)
                slot["doc_routed"] = True
                final_hits = final_hits[:2] + [slot] + [h for h in final_hits[2:]
                                                       if h["chunk_id"] != slot["chunk_id"]]
                final_hits = final_hits[:top_k]
            route_info = {"applied": True, "top_docs": [h.get("source") for h in routed[:5]],
                          "slot_chunk": slot["chunk_id"] if slot else None,
                          "slot_source": slot.get("source") if slot else None}
        return {
            "query": query, "entities": entities,
            "hits": final_hits,
            "dense_hits": dense_hits, "bm25_hits": bm25_hits,
            "candidates": candidates[:30],
            "timings": timings, "reranker_status": rerank_info.get("status", "disabled"),
            "rerank_info": rerank_info,
            "embedding_tokens": embed_tokens,
            "route": route_info,
            "rerank_tokens": sum(int(len((h.get("text") or "")) * 0.7 + len(query) * 0.7)
                                 for h in candidates[:self.rerank.max_candidates])
            if self.rerank_enabled else 0,
            "config_version": self.cfg.get("config_version", ""),
        }
