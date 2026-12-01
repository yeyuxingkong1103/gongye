"""RRF 倒数秩融合（工单03-2 任务3）：把 Dense 与 BM25 两路结果融合。"""
from __future__ import annotations


def rrf_fuse(hit_lists: list[list[dict]], k: int = 60, top_k: int = 20) -> list[dict]:
    """hit_lists: 多个有序命中列表（每项含 chunk）。返回融合后的 top_k，按 chunk_id 去重。"""
    scores: dict[str, float] = {}
    chunk_map: dict[str, dict] = {}
    contrib: dict[str, list[str]] = {}
    for hits in hit_lists:
        for rank, h in enumerate(hits):
            cid = h["chunk"].get("chunk_id")
            if not cid:
                continue
            chunk_map[cid] = h["chunk"]
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
            contrib.setdefault(cid, []).append(f"rank{rank + 1}")
    ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
    return [{"chunk": chunk_map[cid], "score": sc, "rrf_contrib": contrib[cid]} for cid, sc in ordered]
