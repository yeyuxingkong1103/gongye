"""工单5（03-2）—— 工业增强混合检索。

链路：黑话改写/注入过滤 → Dense+BM25 双路并发召回 → RRF 融合 → 图谱增强
→ Reranker 精排（超时/重试/失败降级）→ Top-3。检索明细可落入评测集合。
"""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
WO4 = ROOT / "工单4_多模态知识工程" / "研发" / "src"
for p in (str(ROOT), str(SRC), str(WO4)):
    if str(p) not in sys.path:
        sys.path.insert(0, p)

from farmind.bm25_index import BM25Index              # noqa: E402
from farmind.config import Settings, get_settings     # noqa: E402
from farmind.models import Chunk                      # noqa: E402
from farmind.store import VectorStore                 # noqa: E402
from farmind.storage import CacheStore                # noqa: E402
from farmind.text import AnchorChunker                # noqa: E402
from graph_builder import FiveTupleGraphBuilder       # noqa: E402
from jargon_rewriter import JargonRewriter            # noqa: E402
from reranker import BgeReranker                      # noqa: E402


@dataclass
class RetrievalHit:
    """检索命中明细。"""
    chunk: Chunk
    dense_score: float = 0.0
    bm25_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0

    def to_dict(self) -> dict:
        return {"chunk_id": self.chunk.chunk_id, "source": self.chunk.source,
                "section": self.chunk.section, "content": self.chunk.content,
                "dense_score": round(self.dense_score, 4),
                "bm25_score": round(self.bm25_score, 3),
                "rrf_score": round(self.rrf_score, 5),
                "rerank_score": round(self.rerank_score, 4)}


@dataclass
class RetrievalResult:
    """一次检索的完整结果。"""
    query: str
    standardized: str
    codes: List[str] = field(default_factory=list)
    final: List[RetrievalHit] = field(default_factory=list)
    graph_evidence: List[dict] = field(default_factory=list)
    injections: List[str] = field(default_factory=list)
    reranker_status: str = "ok"
    cache_hit: bool = False
    latency_ms: float = 0.0

    def chunks(self) -> List[Chunk]:
        return [h.chunk for h in self.final]

    def to_dict(self) -> dict:
        return {"query": self.query, "standardized": self.standardized, "codes": self.codes,
                "final": [h.to_dict() for h in self.final],
                "graph_evidence": self.graph_evidence, "injections": self.injections,
                "reranker_status": self.reranker_status, "cache_hit": self.cache_hit,
                "latency_ms": round(self.latency_ms, 2)}


class HybridRetriever:
    """工业增强 RAG 检索器。"""

    def __init__(self, settings: Optional[Settings] = None,
                 reranker: Optional[BgeReranker] = None,
                 cache: Optional[CacheStore] = None) -> None:
        self.cfg = settings or get_settings()
        self.reranker = reranker or BgeReranker()
        self.cache = cache or CacheStore()
        self.rewriter = JargonRewriter(self.cache)
        self.store = VectorStore()
        self.bm25 = BM25Index()
        self.graph = FiveTupleGraphBuilder().build()
        self.chunks: List[Chunk] = []
        self.latencies: List[float] = []
        self._built = False

    def build(self) -> "HybridRetriever":
        """构建锚点切块索引（向量 + BM25）。"""
        self.chunks = AnchorChunker().chunk_all()
        self.store.upsert(self.chunks)
        self.bm25.build(self.chunks)
        self._built = True
        return self

    # ---------- 召回与融合 ----------
    def _dense(self, query: str) -> List[Tuple[Chunk, float]]:
        return self.store.search(query, top_k=self.cfg.dense_top_k)

    def _bm25(self, query: str) -> List[Tuple[Chunk, float]]:
        return self.bm25.search(query, top_k=self.cfg.dense_top_k)

    def _rrf(self, lists: List[List[Tuple[Chunk, float]]]) -> List[Tuple[Chunk, float]]:
        """RRF 融合：score = Σ 1/(k + rank)。"""
        scores: Dict[str, float] = {}
        objs: Dict[str, Chunk] = {}
        for lst in lists:
            for rank, (chunk, _) in enumerate(lst):
                scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + 1.0 / (self.cfg.rrf_k + rank + 1)
                objs[chunk.chunk_id] = chunk
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return [(objs[cid], sc) for cid, sc in ranked]

    def _graph_boost(self, codes: List[str], fused: List[Tuple[Chunk, float]]
                     ) -> Tuple[List[Tuple[Chunk, float]], List[dict]]:
        """用图谱根因/备件关键词提升相关块，输出图谱证据。"""
        evidence, keywords = [], []
        for code in codes:
            roots = self.graph.query_root_causes(code)
            spares = self.graph.query_spares(code)
            if roots or spares:
                evidence.append({"fault_code": code, "root_causes": roots, "spares": spares})
                keywords += [r[:8] for r in roots if r] + spares
        if not keywords or not fused:
            return fused, evidence
        max_rrf = max(sc for _, sc in fused) or 1.0
        boosted = []
        for chunk, sc in fused:
            bonus = sum(1 for kw in keywords if kw and kw.lower() in chunk.content.lower())
            boosted.append((chunk, sc + self.cfg.graph_weight * max_rrf * min(bonus, 2)))
        boosted.sort(key=lambda x: x[1], reverse=True)
        return boosted, evidence

    async def _rerank(self, query: str, fused: List[Tuple[Chunk, float]], top_k: int
                      ) -> Tuple[List[Tuple[Chunk, float]], str]:
        """精排：超时 3s、重试 ≤2，失败降级为 RRF 排序。"""
        for attempt in range(self.cfg.reranker_max_retry + 1):
            try:
                res = await asyncio.wait_for(
                    asyncio.to_thread(self.reranker.rerank, query, fused, top_k),
                    timeout=self.cfg.reranker_timeout_s)
                return res, "ok"
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.01 * (attempt + 1))
        return fused[:top_k], "fallback"

    async def retrieve_async(self, query: str, top_k: Optional[int] = None,
                             use_cache: bool = True) -> RetrievalResult:
        """异步混合检索。"""
        if not self._built:
            self.build()
        top_k = top_k or self.cfg.final_top_k
        t0 = time.perf_counter()
        rw = self.rewriter.rewrite(query)
        std = rw.standardized

        cached = self.cache.get(self.cache.make_key(std, "retrieval")) if use_cache else None
        if cached:
            hits, status, g_ev = cached
            res = RetrievalResult(query, std, rw.codes, hits, g_ev, rw.injections,
                                  status, cache_hit=True)
            res.latency_ms = (time.perf_counter() - t0) * 1000
            self.latencies.append(res.latency_ms)
            return res

        dense, bm = await asyncio.gather(
            asyncio.to_thread(self._dense, std),
            asyncio.to_thread(self._bm25, std))
        fused = self._rrf([dense, bm])
        fused, g_ev = self._graph_boost(rw.codes, fused)
        reranked, status = await self._rerank(std, fused, top_k)

        dense_map = {c.chunk_id: s for c, s in dense}
        bm_map = {c.chunk_id: s for c, s in bm}
        rrf_map = {c.chunk_id: s for c, s in fused}
        hits = [RetrievalHit(c, dense_map.get(c.chunk_id, 0), bm_map.get(c.chunk_id, 0),
                             rrf_map.get(c.chunk_id, 0), rs) for c, rs in reranked]

        if use_cache:
            self.cache.set(self.cache.make_key(std, "retrieval"), (hits, status, g_ev), ttl=300)
        res = RetrievalResult(query, std, rw.codes, hits, g_ev, rw.injections, status)
        res.latency_ms = (time.perf_counter() - t0) * 1000
        self.latencies.append(res.latency_ms)
        return res

    def retrieve_sync(self, query: str, top_k: Optional[int] = None, use_cache: bool = True) -> RetrievalResult:
        """同步封装（供脚本/测试调用）。"""
        return asyncio.run(self.retrieve_async(query, top_k, use_cache))

    def percentile_stats(self) -> dict:
        """p50/p95 时延统计。"""
        if not self.latencies:
            return {"count": 0}
        ordered = sorted(self.latencies)
        p50 = ordered[int(0.5 * (len(ordered) - 1))]
        p95 = ordered[int(0.95 * (len(ordered) - 1))]
        return {"count": len(ordered), "p50_ms": round(p50, 2), "p95_ms": round(p95, 2)}

    def cost_report(self) -> dict:
        """检索成本：Embedding token + 缓存命中。"""
        return {"embedding": self.store.embedder.cost_report(),
                "rewrite_cache": self.rewriter.cache_stats(),
                "latency": self.percentile_stats()}
