# -*- coding: utf-8 -*-
"""RRF（Reciprocal Rank Fusion）多路召回融合。

公式：score(d) = Σ_i  w_i / (k + rank_i(d))
其中 k 默认 60，w_i 为各路权重。RRF 只依赖排名，可有效融合异构检索器。

额外实现"短码保护"：查询中的 ERR04 / KM1 等精确短码命中者附加保护分，
避免"语义相近但代码不同"的 Chunk 把正确代码挤出 Top-3（工单 02 缺陷一）。
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from src.core.models import Chunk, RetrievedChunk


class RRFFusion:
    """RRF 融合器。"""

    def __init__(self, k: int = 60, dense_weight: float = 1.0,
                 bm25_weight: float = 1.0, code_bonus: float = 0.02) -> None:
        self.k = k
        self.dense_weight = dense_weight
        self.bm25_weight = bm25_weight
        self.code_bonus = code_bonus

    def fuse(self, dense: List[Tuple[Chunk, float]],
             bm25: List[Tuple[Chunk, float]],
             query_codes: List[str] | None = None) -> List[RetrievedChunk]:
        """融合两路结果，去重并按融合分数降序返回。"""
        pool: Dict[str, RetrievedChunk] = {}
        for rank, (chunk, score) in enumerate(dense, start=1):
            item = pool.setdefault(chunk.chunk_id, RetrievedChunk(chunk=chunk))
            item.dense_score = score
            item.dense_rank = rank
            item.score += self.dense_weight / (self.k + rank)
        for rank, (chunk, score) in enumerate(bm25, start=1):
            item = pool.setdefault(chunk.chunk_id, RetrievedChunk(chunk=chunk))
            item.bm25_score = score
            item.bm25_rank = rank
            item.score += self.bm25_weight / (self.k + rank)
        # 短码精确保护
        codes = {c.upper() for c in (query_codes or [])}
        if codes:
            for item in pool.values():
                text_upper = item.chunk.text.upper()
                if any(code in text_upper for code in codes):
                    item.score += self.code_bonus
        return sorted(pool.values(), key=lambda x: x.score, reverse=True)

    def stats(self) -> Dict[str, float]:
        return {"k": self.k, "dense_weight": self.dense_weight,
                "bm25_weight": self.bm25_weight, "code_bonus": self.code_bonus}
