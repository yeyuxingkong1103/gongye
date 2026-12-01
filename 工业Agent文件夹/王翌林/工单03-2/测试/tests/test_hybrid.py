# -*- coding: utf-8 -*-
"""任务2/3：Dense 召回、RRF 融合与并发双路召回。"""
from __future__ import annotations

import asyncio

from wo032.retrieval.dense import DenseIndex
from wo032.retrieval.hybrid import HybridRetriever


def test_dense_returns_self_for_own_vector():
    index = DenseIndex("anchor").load()
    assert index.count() == 203
    vector = index.matrix[0]
    hits = index.search(vector, top_k=1)
    assert hits[0]["chunk_id"] == index.ids[0]


def test_rrf_fuse_dedupes_and_sorts():
    a = [{"chunk_id": "c1", "dense_score": 0.9}, {"chunk_id": "c2", "dense_score": 0.8}]
    b = [{"chunk_id": "c2", "bm25_score": 5.0}, {"chunk_id": "c3", "bm25_score": 4.0}]
    fused = HybridRetriever.rrf_fuse([("dense", a, 1.0), ("bm25", b, 1.0)], k=60)
    ids = [h["chunk_id"] for h in fused]
    assert ids[0] == "c2"  # 两路都命中，RRF 分数最高
    assert len(ids) == len(set(ids)) == 3


def test_parallel_dual_recall_saves_time():
    retriever = HybridRetriever()
    result = asyncio.run(retriever.retrieve("变频器 ERR04 过流", {"fault_codes": ["ERR04"]}))
    timings = result["timings"]
    assert timings["dense_ms"] > 0 and timings["bm25_ms"] > 0
    # 双路并发：墙钟不叠加为两路之和（允许线程调度的小额开销）
    assert timings["dual_wall_ms"] > 0
    assert timings["dual_wall_ms"] <= timings["serial_dual_ms"] + 5
    assert len(result["hits"]) == 3
    assert result["hits"][0]["chunk_id"]


def test_dual_channel_candidates():
    retriever = HybridRetriever()
    result = asyncio.run(retriever.retrieve("电机轴承温度高", {}))
    assert len(result["dense_hits"]) == 20
    assert len(result["bm25_hits"]) >= 20
    assert len(result["candidates"]) > 3
