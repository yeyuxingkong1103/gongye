# -*- coding: utf-8 -*-
"""RRF 融合（Reciprocal Rank Fusion，倒数排名融合）。

公式（中文拆解）：
    RRF(d) = Σ_i  w_i / (k + rank_i(d))
- rank_i(d)：文档 d 在第 i 路召回里的名次（从 1 开始）；
- k：平滑常数，取 60，作用是压住“第 1 名与第 2 名”的差距，避免单路霸榜；
- w_i：各路权重，Dense / BM25 取 1.0，图谱证据取 GRAPH_WEIGHT（0.18），
  因为图谱是“旁证”，命中关系不代表文档一定相关。

为什么用 RRF 而不是把分数直接相加：
Dense 的余弦相似度在 0~1，BM25 是 0~30+ 的无界分，量纲不同，直接相加会让
BM25 一家独大；RRF 只看名次，天然免疫量纲差异，是工业界最常用的融合手段。
"""
from collections import defaultdict
from typing import Dict, List

from . import config
from .models import FusedHit


class RRFFusion:
    """把多路召回的排名融合为统一候选集。"""

    def __init__(self, rrf_k: int = None, graph_weight: float = None) -> None:
        self.rrf_k = rrf_k or config.RRF_K
        self.graph_weight = graph_weight if graph_weight is not None else config.GRAPH_WEIGHT

    def fuse(self, ranked: Dict[str, List[dict]], topk: int = None) -> List[FusedHit]:
        """ranked: {"dense": [...], "bm25": [...], "graph": [...]} → FusedHit 列表。"""
        topk = topk or config.FUSION_TOP_K
        scores: Dict[str, float] = defaultdict(float)
        holders: Dict[str, dict] = {}
        ranks: Dict[str, Dict[str, int]] = defaultdict(dict)
        raw: Dict[str, Dict[str, float]] = defaultdict(dict)
        for source, items in ranked.items():
            weight = self.graph_weight if source == "graph" else 1.0
            for item in items:
                chunk = item["chunk"]
                cid = chunk["chunk_id"]
                holders.setdefault(cid, chunk)
                ranks[cid][source] = item["rank"]
                raw[cid][source] = float(item.get("score", 0.0))
                scores[cid] += weight / (self.rrf_k + item["rank"])
        order = sorted(scores, key=lambda cid: scores[cid], reverse=True)[:topk]
        fused: List[FusedHit] = []
        for cid in order:
            chunk = holders[cid]
            fused.append(FusedHit(
                parent_id=cid,
                text=chunk["text"],
                section=chunk.get("section", ""),
                doc_id=chunk["doc_id"],
                dense_rank=ranks[cid].get("dense", 0),
                bm25_rank=ranks[cid].get("bm25", 0),
                graph_rank=ranks[cid].get("graph", 0),
                rrf_score=round(scores[cid], 6),
                meta={"chunk": chunk, "scores": raw[cid]},
            ))
        return fused
