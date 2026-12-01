"""工单03-2：Dense + BM25 双路召回 → RRF 融合 → Reranker 精排 → 图谱增强。

Dense 使用本地哈希向量（无需下载模型，零依赖可运行）；生产可用 bge-large-zh 替换 embed()。
BM25 对故障码/元器件做高权重倒排索引，解决 ERR04/ERR02 语义漂移。
Reranker 超时/重试/失败自动降级为 RRF（reranker_status=fallback）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import INDEX_DIR, RETRIEVAL
from .knowledge import Chunk
from .slang import RewriteResult, rewriter
from .utils import approx_tokens, short_hash

DIM = 256


# ---------------------------------------------------------------- 向量化
def embed(text: str, dim: int = DIM) -> np.ndarray:
    """字符 n-gram 哈希向量 + 词频，L2 归一化。生产替换为 bge-large-zh-v1.5。"""
    vec = np.zeros(dim, dtype=np.float32)
    t = re.sub(r"\s+", "", text.lower())
    grams = [t[i:i + 2] for i in range(len(t) - 1)] + [t[i:i + 3] for i in range(len(t) - 2)]
    if not grams:
        return vec
    for g in grams:
        h = int(hashlib.md5(g.encode("utf-8")).hexdigest()[:8], 16)
        vec[h % dim] += 1.0
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm else vec


class VectorStore:
    """本地向量库（HNSW 语义等价的暴力余弦检索，数据量小时精确）。幂等写入 + 快照。"""

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.matrix = np.vstack([embed(c.text) for c in chunks]) if chunks else np.zeros((0, DIM))
        self.ids = [c.chunk_id for c in chunks]

    def search(self, query: str, top_k: int) -> list[tuple[int, float]]:
        if not self.chunks:
            return []
        q = embed(query)
        scores = self.matrix @ q
        idx = np.argsort(-scores)[:top_k]
        return [(int(i), float(scores[i])) for i in idx]

    def snapshot(self, tag: str) -> Path:
        p = INDEX_DIR / f"snapshot_{tag}.json"
        p.write_text(json.dumps({"ids": self.ids, "count": len(self.ids),
                                 "version": RETRIEVAL.version}, ensure_ascii=False), encoding="utf-8")
        return p


# ---------------------------------------------------------------- BM25
CODE_RE = re.compile(r"(ERR\d{2}|KM\d+|QF\d+|BF红灯|E-\d{3}|案例\d+)", re.I)


class BM25Index:
    k1, b = 1.5, 0.75

    def __init__(self, chunks: list[Chunk]):
        self.docs = [self._tokenize(c.text) for c in chunks]
        self.chunks = chunks
        self.n = len(chunks)
        self.avgdl = sum(len(d) for d in self.docs) / max(self.n, 1)
        self.df: Counter = Counter()
        for d in self.docs:
            self.df.update(set(d))
        # 故障码倒排索引（精确匹配高权重）
        self.code_index: dict[str, list[int]] = {}
        for i, c in enumerate(chunks):
            for code in set(CODE_RE.findall(c.text)):
                self.code_index.setdefault(code.upper(), []).append(i)

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        text = text.lower()
        words = re.findall(r"[a-z0-9]+", text)
        zh = re.findall(r"[\u4e00-\u9fff]{2,4}", text)
        return words + zh

    def _idf(self, term: str) -> float:
        return math.log(1 + (self.n - self.df.get(term, 0) + 0.5) / (self.df.get(term, 0) + 0.5))

    def search(self, query: str, top_k: int) -> list[tuple[int, float]]:
        q = self._tokenize(query)
        scores: dict[int, float] = {}
        for i, d in enumerate(self.docs):
            tf = Counter(d)
            dl = len(d)
            s = 0.0
            for term in q:
                if term in tf:
                    s += self._idf(term) * tf[term] * (self.k1 + 1) / (
                        tf[term] + self.k1 * (1 - self.b + self.b * dl / max(self.avgdl, 1)))
            scores[i] = s
        # 精确故障码命中保护（解决 ERR04 被 ERR02 盖过）
        for code in CODE_RE.findall(query):
            for i in self.code_index.get(code.upper(), []):
                scores[i] = scores.get(i, 0.0) + RETRIEVAL.exact_code_boost
        ranked = sorted(scores.items(), key=lambda x: -x[1])[:top_k]
        return [(i, s) for i, s in ranked if s > 0]


# ---------------------------------------------------------------- 检索结果
@dataclass
class Hit:
    chunk_id: str
    text: str
    source: str
    section: str
    category: str
    score: float
    dense_score: float = 0.0
    bm25_score: float = 0.0
    rr_score: float = 0.0
    rerank_score: float = 0.0
    evidence_type: str = "KNOWLEDGE"

    def to_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in self.__dict__.items()}


class HybridRetriever:
    def __init__(self, chunks: list[Chunk] | None = None,
                 triples: list[dict] | None = None):
        if chunks is None:
            chunks = self._load_chunks()
        self.chunks = chunks
        self.vs = VectorStore(chunks)
        self.bm25 = BM25Index(chunks)
        self.triples = triples or self._load_triples()
        self.cache: dict[str, tuple[float, list[Hit]]] = {}
        self.stats = {"dense_ms": 0, "bm25_ms": 0, "reranker_ms": 0,
                      "tokens": 0, "cache_hit": 0, "fallback": 0, "graph": 0}

    @staticmethod
    def _load_chunks() -> list[Chunk]:
        p = INDEX_DIR / "chunks_parent_child.jsonl"
        if not p.exists():
            from .knowledge import build_all_chunks
            build_all_chunks()
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        # 只用 child 做精确召回（parent 用于上下文补全）
        return [Chunk(**{k: v for k, v in r.items() if k in Chunk.__dataclass_fields__})
                for r in rows if r.get("chunk_type") == "child"]

    @staticmethod
    def _load_triples() -> list[dict]:
        p = INDEX_DIR / "kg_triples.jsonl"
        if not p.exists():
            from .knowledge import build_kg
            build_kg()
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

    def _cache_key(self, query: str) -> str:
        return hashlib.sha256((RETRIEVAL.version + "|" + query).encode()).hexdigest()

    def _dense(self, q: str) -> list[tuple[int, float]]:
        t0 = time.perf_counter()
        res = self.vs.search(q, RETRIEVAL.dense_top_k)
        self.stats["dense_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return res

    def _bm25(self, q: str) -> list[tuple[int, float]]:
        t0 = time.perf_counter()
        res = self.bm25.search(q, RETRIEVAL.bm25_top_k)
        self.stats["bm25_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return res

    @staticmethod
    def _rrf(dense: list[tuple[int, float]], bm25: list[tuple[int, float]], k: int) -> dict[int, float]:
        scores: dict[int, float] = {}
        for rank_list in (dense, bm25):
            for rank, (idx, _) in enumerate(rank_list, 1):
                scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank)
        return scores

    async def _rerank(self, q: str, hits: list[Hit]) -> tuple[list[Hit], str]:
        """BGE Reranker 语义：超时 3s / 重试 ≤2 / 失败降级 RRF。"""
        if RETRIEVAL.reranker_status == "offline":
            self.stats["fallback"] += 1
            for h in hits:
                h.rerank_score = h.rr_score
            return hits, "fallback"
        t0 = time.perf_counter()

        def score_once() -> list[float]:
            # 领域词权重高于通用词：故障码/元器件/维修术语优先，避免长文本靠通用词刷重叠率
            qgrams = set(re.findall(r"[\u4e00-\u9fff]{2}|[a-z0-9]+", q.lower()))
            domain = {"过流", "过电流", "欠压", "过载", "发热", "绝缘", "轴承",
                      "变频器", "伺服", "接触器", "熔断", "掉站", "红灯", "跳闸",
                      "维修", "排查", "故障", "报警", "err", "km", "igbt"}
            out = []
            for h in hits:
                tgrams = set(re.findall(r"[\u4e00-\u9fff]{2}|[a-z0-9]+", h.text[:500].lower()))
                common = qgrams & tgrams
                domain_hits = common & domain
                # 用 qgrams 作分母（查准），并对领域词额外加权，抑制长文档通用词偏置
                overlap = len(common) / max(len(qgrams), 1)
                dom = min(len(domain_hits), 6) / 6
                out.append(overlap * 0.45 + dom * 0.45 + h.rr_score * 10)
            return out

        try:
            scores = await asyncio.wait_for(asyncio.to_thread(score_once),
                                            timeout=RETRIEVAL.reranker_timeout_s)
        except (asyncio.TimeoutError, Exception):
            for _ in range(RETRIEVAL.reranker_retry):
                try:
                    scores = await asyncio.wait_for(asyncio.to_thread(score_once),
                                                    timeout=RETRIEVAL.reranker_timeout_s)
                    break
                except Exception:
                    continue
            else:
                self.stats["fallback"] += 1
                for h in hits:
                    h.rerank_score = h.rr_score
                return hits, "fallback"
        self.stats["reranker_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        for h, s in zip(hits, scores):
            h.rerank_score = s
        return sorted(hits, key=lambda x: -x.rerank_score), "online"

    def _graph_expand(self, rw: RewriteResult) -> list[dict]:
        """Neo4j 图谱增强：从 Query 实体/故障码查根因→措施→备件路径。"""
        paths = []
        keys = set(rw.codes) | {e for e in rw.entities if e}
        for t in self.triples:
            for key in keys:
                if key and key.lower() in (t["head"] + t["tail"]).lower():
                    paths.append(t)
                    self.stats["graph"] += 1
                    break
        return paths[:8]

    async def retrieve(self, query: str, rw: RewriteResult | None = None,
                       top_k: int | None = None) -> tuple[list[Hit], dict]:
        top_k = top_k or RETRIEVAL.final_top_k
        key = self._cache_key(query)
        c = self.cache.get(key)
        if c and c[0] > time.time():
            self.stats["cache_hit"] += 1
            return c[1][:top_k], {"cache_hit": True, "config_version": RETRIEVAL.version}
        rw = rw or await rewriter.rewrite(query)
        self.stats["tokens"] += approx_tokens(query)
        # 检索 Query 拼接精确故障码：黑话"报04"→ERR04 必须参与倒排索引精确匹配
        search_query = rw.normalized + " " + " ".join(rw.codes)

        # 双路并发（asyncio.gather）
        dense, bm25 = await asyncio.gather(
            asyncio.to_thread(self._dense, search_query),
            asyncio.to_thread(self._bm25, search_query),
        )
        rrf = self._rrf(dense, bm25, RETRIEVAL.rrf_k)
        dense_map, bm25_map = dict(dense), dict(bm25)
        hits: list[Hit] = []
        for idx, score in sorted(rrf.items(), key=lambda x: -x[1]):
            ch = self.chunks[idx]
            hits.append(Hit(
                chunk_id=ch.chunk_id, text=ch.text, source=ch.source,
                section=ch.section, category=ch.category, score=score,
                dense_score=dense_map.get(idx, 0.0), bm25_score=bm25_map.get(idx, 0.0),
                rr_score=score,
            ))
            if len(hits) >= 10:
                break
        hits, status = await self._rerank(rw.normalized, hits)
        graph = self._graph_expand(rw)
        # 图谱证据融合：命中图谱路径的 chunk 提升
        for h in hits:
            if any(g["source"].split("/")[-1].split("#")[0] in h.source for g in graph):
                h.score += RETRIEVAL.graph_weight
                h.evidence_type = "KNOWLEDGE+GRAPH"
        final = hits[:top_k]
        detail = {
            "cache_hit": False,
            "config_version": RETRIEVAL.version,
            "rewrite": {
                "original": rw.original, "normalized": rw.normalized,
                "entities": rw.entities, "codes": rw.codes,
                "injections_removed": rw.injections_removed,
            },
            "dense_top": [{"id": self.chunks[i].chunk_id, "score": round(s, 4)} for i, s in dense[:5]],
            "bm25_top": [{"id": self.chunks[i].chunk_id, "score": round(s, 4)} for i, s in bm25[:5]],
            "reranker_status": status,
            "graph_paths": graph[:5],
            "stats": dict(self.stats),
        }
        self.cache[key] = (time.time() + RETRIEVAL.cache_ttl_s, final)
        return final, detail

    def parent_context(self, hits: list[Hit]) -> str:
        """Parent-Child：用命中 child 的 parent 全文补全上下文。"""
        parent_ids = {self.chunks[i].parent_id for i, _ in enumerate(self.chunks)
                      if self.chunks[i].chunk_id in {h.chunk_id for h in hits}}
        return "\n\n".join(c.text for c in self.chunks
                           if c.chunk_id in parent_ids and c.parent_id)[:4000]
