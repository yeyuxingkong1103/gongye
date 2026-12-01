# -*- coding: utf-8 -*-
"""混合召回流水线：Dense + BM25 + 图谱三路并发，RRF 融合后精排。

并发设计：
- 三路召回互不依赖，用 asyncio.to_thread 放进线程池并行执行；
- CPU 密集型（NumPy 矩阵乘、BM25 累加）在线程中释放 GIL 的时机有限，
  因此收益主要来自“图谱匹配与小规模检索”的重叠，加速比通常在 1.1~1.3×；
- 用 asyncio.gather 收集，单路异常不影响其他两路（降级为空列表）。
"""
import asyncio
import time
from typing import Dict, List, Tuple

from . import config
from .data import KnowledgeBase
from .fusion import RRFFusion
from .graph_boost import GraphBooster
from .index import BM25Index, DenseIndex
from .models import FusedHit
from .rerank import HybridReranker


class HybridRetriever:
    """父块级混合检索器：一个父块占一个 Top-K 名额，直接给 LLM 充足上下文。"""

    def __init__(self, kb: KnowledgeBase = None) -> None:
        self.kb = kb or KnowledgeBase()
        self.parents: List[dict] = list(self.kb.parents.values())
        self.dense = DenseIndex(self.parents, use_parent=False)
        self.bm25 = BM25Index(self.parents)
        self.graph = GraphBooster(self.kb.graph)
        self.fusion = RRFFusion()
        self.reranker = HybridReranker()

    def _safe(self, fn, *args):
        """单路失败降级为空，保证主链路可用。"""
        try:
            return fn(*args)
        except Exception:  # noqa: BLE001 - 检索降级优先于整体失败
            return []

    async def retrieve(self, query: str, entities: List[str], topk: int = None
                       ) -> Tuple[List[FusedHit], Dict[str, float]]:
        """三路并发召回 → RRF 融合 → 精排 Top-K。"""
        topk = topk or config.FINAL_TOP_K
        stage: Dict[str, float] = {}
        start = time.perf_counter()
        dense_task = asyncio.to_thread(self._safe, self.dense.search, query, config.DENSE_TOP_K)
        bm25_task = asyncio.to_thread(self._safe, self.bm25.search, query, config.BM25_TOP_K, entities)
        graph_task = asyncio.to_thread(self._safe, self.graph.rank, entities, self.parents)
        dense_r, bm25_r, graph_r = await asyncio.gather(dense_task, bm25_task, graph_task)
        stage["recall_ms"] = round((time.perf_counter() - start) * 1000, 2)
        if not dense_r and not bm25_r and not graph_r:
            return [], stage

        start = time.perf_counter()
        fused = self.fusion.fuse({"dense": dense_r, "bm25": bm25_r, "graph": graph_r})
        stage["fuse_ms"] = round((time.perf_counter() - start) * 1000, 2)

        start = time.perf_counter()
        ranked = self.reranker.score_all(fused, query, entities)
        stage["rerank_ms"] = round((time.perf_counter() - start) * 1000, 2)
        stage["candidates"] = len(ranked)
        return ranked[:topk], stage
