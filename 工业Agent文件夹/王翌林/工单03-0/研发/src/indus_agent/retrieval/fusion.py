# -*- coding: utf-8 -*-
"""任务3：RRF 多路融合与去重。"""
from __future__ import annotations

from typing import Dict, List, Tuple

from ..common.config import CONFIG


def rrf_fuse(dense_hits: List[Dict], bm25_hits: List[Dict], k: int = CONFIG.RRF_K,
             weights: Tuple[float, float] = (1.0, 1.0)) -> List[Dict]:
    """Reciprocal Rank Fusion：score = Σ w_i / (k + rank_i)。

    输入命中需包含 chunk_id 与 payload（或直接为 chunk 字典）。
    输出按 RRF 分数降序、按 chunk_id 去重，保留两路原始排名与分数。
    """
    fused: Dict[str, Dict] = {}
    for route, hits, weight in (("dense", dense_hits, weights[0]), ("bm25", bm25_hits, weights[1])):
        for rank, hit in enumerate(hits, start=1):
            cid = hit.get("chunk_id")
            if not cid:
                continue
            payload = hit.get("payload") or {k2: v for k2, v in hit.items()
                                             if k2 not in {"score", "rank"}}
            item = fused.setdefault(cid, {
                "chunk_id": cid, "rrf_score": 0.0, "payload": payload,
                "dense_rank": None, "dense_score": None,
                "bm25_rank": None, "bm25_score": None,
            })
            item["rrf_score"] += weight / (k + rank)
            if route == "dense":
                item["dense_rank"] = rank
                item["dense_score"] = round(float(hit.get("score", 0.0)), 6)
            else:
                item["bm25_rank"] = rank
                item["bm25_score"] = round(float(hit.get("score", 0.0)), 6)
    return sorted(fused.values(), key=lambda x: x["rrf_score"], reverse=True)


def dedupe_by_section(hits: List[Dict], max_per_section: int = 1) -> List[Dict]:
    """同一章节只保留最高分片段，避免 Top-3 被同一案例占满。"""
    seen: Dict[str, int] = {}
    out: List[Dict] = []
    for h in hits:
        p = h.get("payload", {})
        key = f"{p.get('doc_id')}::{p.get('section')}"
        if seen.get(key, 0) >= max_per_section:
            continue
        seen[key] = seen.get(key, 0) + 1
        out.append(h)
    return out
