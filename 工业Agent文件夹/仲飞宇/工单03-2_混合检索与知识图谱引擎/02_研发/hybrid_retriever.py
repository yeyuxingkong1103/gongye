#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 任务2/3 —— Dense + BM25 双路召回与 RRF 融合。
职责：中文向量检索(Top-20)、BM25倒排索引(代码/元器件/备件加权)、
      asyncio.gather 并发、p50/p95、含配置版本号的缓存、Embedding Token 成本。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
=============================================================================
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import re
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from demo_data import Chunk, KnowledgeBase
from mock_stores import DeterministicEmbedding, MockRedis


@dataclass
class RetrievalHit:
    """单路召回命中项。"""
    chunk_id: str
    score: float
    source: str
    title: str = ""
    content: str = ""
    doc: str = ""


class HybridRetriever:
    """混合检索器：Dense 语义召回 + BM25 精确召回 + RRF 融合。"""

    BM25_K1 = 1.5
    BM25_B = 0.75
    EXACT_CODE_WEIGHT = 8.0     # 精确故障码命中的强加权：保证 ERR04 不被 ERR02 盖过
    FIELD_WEIGHT = 3.0          # 故障码/元器件/备件字段的权重
    RRF_K = 60                  # RRF 公式中的平滑常数

    def __init__(self, kb: KnowledgeBase, cache: MockRedis | None = None,
                 config_version: str = "retrieval-v1.0") -> None:
        self.kb = kb
        self.cache = cache or MockRedis()
        self.config_version = config_version
        self.embedder = DeterministicEmbedding()
        self._vectors = {c.chunk_id: self.embedder.embed(c.searchable_text())
                         for c in kb.chunks}
        self._bm25_index: dict[str, dict[str, float]] = {}
        self._doc_len: dict[str, int] = {}
        self._avgdl = 0.0
        self._build_bm25_index()
        self.latencies: list[float] = []

    # ------------------------------------------------------------------
    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """分词：保留英文/数字编码整体，中文按 1-gram + 2-gram 切分。"""
        words = re.findall(r"[A-Za-z0-9]+", text)
        cn = re.findall(r"[\u4e00-\u9fff]+", text)
        grams = list(cn)
        grams += [seg[i:i + 2] for seg in cn for i in range(len(seg) - 1)]
        return words + grams

    def _build_bm25_index(self) -> None:
        """构建倒排索引：普通文本权重1，故障码/元器件/备件字段权重3。"""
        term_freq: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for c in self.kb.chunks:
            weighted_terms = self._tokenize(c.searchable_text())
            weighted_terms += (self._tokenize(" ".join(c.fault_codes + c.components
                                                        + c.spares)) * 3)
            self._doc_len[c.chunk_id] = len(weighted_terms)
            for t in weighted_terms:
                term_freq[t][c.chunk_id] += 1.0
        self._bm25_index = {t: dict(d) for t, d in term_freq.items()}
        self._avgdl = sum(self._doc_len.values()) / max(len(self._doc_len), 1)

    # ------------------------------------------------------------------
    def bm25_search(self, query: str, topk: int = 20) -> list[RetrievalHit]:
        """BM25 检索；故障码/元器件/备件精确匹配额外加分。"""
        n = len(self.kb.chunks)
        scores: dict[str, float] = defaultdict(float)
        for term in set(self._tokenize(query)):
            postings = self._bm25_index.get(term, {})
            df = len(postings)
            if df == 0:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for cid, tf in postings.items():
                dl = self._doc_len[cid]
                denom = tf + self.BM25_K1 * (1 - self.BM25_B +
                                             self.BM25_B * dl / self._avgdl)
                scores[cid] += idf * tf * (self.BM25_K1 + 1) / denom
        q_codes = [t for t in re.findall(r"[A-Za-z0-9]+", query)
                   if re.fullmatch(r"ERR\d{2}|(KM|QF)\d|BF|HD\d{3,4}", t, re.I)]
        for c in self.kb.chunks:
            for code in q_codes:
                if code.upper() in [x.upper() for x in
                                    (c.fault_codes + c.components + c.spares)]:
                    scores[c.chunk_id] += self.EXACT_CODE_WEIGHT
        return self._to_hits(scores, topk, "bm25")

    def dense_search(self, query: str, topk: int = 20) -> list[RetrievalHit]:
        """Dense 向量检索：余弦相似度 Top-20（向量库替身）。"""
        qv = self.embedder.embed(query)
        scores = {cid: self.embedder.cosine(qv, vec)
                  for cid, vec in self._vectors.items()}
        return self._to_hits(scores, topk, "dense")

    def _to_hits(self, scores: dict[str, float], topk: int,
                 source: str) -> list[RetrievalHit]:
        """按分数降序取 Top-K 并补齐标题/正文。"""
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:topk]
        hits = []
        for cid, score in ranked:
            c = self.kb.get_chunk(cid)
            if c:
                hits.append(RetrievalHit(cid, round(score, 4), source,
                                         c.title, c.content, c.doc))
        return hits

    # ------------------------------------------------------------------
    def rrf_fuse(self, dense: list[RetrievalHit], bm25: list[RetrievalHit],
                 k: int = RRF_K) -> list[dict[str, Any]]:
        """RRF 融合：RRF(d) = Σ_{r∈R} 1/(k + rank_r(d))，rank 从1开始。"""
        fused: dict[str, float] = defaultdict(float)
        evidence: dict[str, RetrievalHit] = {}
        for hits in (dense, bm25):
            for rank, h in enumerate(hits, start=1):
                fused[h.chunk_id] += 1.0 / (k + rank)
                evidence.setdefault(h.chunk_id, h)
        return [{"chunk_id": cid, "rrf_score": round(score, 6),
                 "title": evidence[cid].title, "content": evidence[cid].content,
                 "doc": evidence[cid].doc, "sources": sorted({
                     h.source for lst in (dense, bm25) for h in lst
                     if h.chunk_id == cid})}
                for cid, score in sorted(fused.items(),
                                         key=lambda x: x[1], reverse=True)]

    # ------------------------------------------------------------------
    def _cache_key(self, query: str) -> str:
        """缓存键含配置版本号：配置变更后旧缓存自动失效。"""
        h = hashlib.md5(query.encode("utf-8")).hexdigest()
        return f"retrieval:v:{self.config_version}:{h}"

    async def retrieve_async(self, query: str) -> dict[str, Any]:
        """并发执行 Dense 与 BM25 两路召回（asyncio.gather + to_thread）。"""
        cached = self.cache.get(self._cache_key(query))
        if cached is not None:
            return {**cached, "cache_hit": True}
        t0 = time.perf_counter()
        dense, bm25 = await asyncio.gather(
            asyncio.to_thread(self.dense_search, query),
            asyncio.to_thread(self.bm25_search, query))
        fused = self.rrf_fuse(dense, bm25)
        elapsed = (time.perf_counter() - t0) * 1000
        self.latencies.append(elapsed)
        data = {"dense_top20": [h.chunk_id for h in dense],
                "bm25_top20": [h.chunk_id for h in bm25],
                "fused": fused, "latency_ms": round(elapsed, 2),
                "config_version": self.config_version, "cache_hit": False}
        self.cache.set(self._cache_key(query), data, ttl=1800)
        return data

    def search(self, query: str) -> dict[str, Any]:
        """同步检索入口。"""
        return asyncio.run(self.retrieve_async(query))

    # ------------------------------------------------------------------
    def latency_stats(self) -> dict[str, float]:
        """返回 p50 / p95 时延（毫秒）。"""
        if not self.latencies:
            return {"p50_ms": 0.0, "p95_ms": 0.0}
        s = sorted(self.latencies)
        return {"p50_ms": round(statistics.median(s), 2),
                "p95_ms": round(s[min(int(len(s) * 0.95), len(s) - 1)], 2)}

    def embedding_cost(self, queries: list[str]) -> dict[str, Any]:
        """Embedding Token 成本估算（单价为演示标定，非真实账单）。"""
        tokens = sum(self.embedder.token_count(q) for q in queries)
        return {"queries": len(queries), "tokens": tokens,
                "unit_price_per_1k": 0.0005,
                "cost_cny": round(tokens / 1000 * 0.0005, 6)}
