"""
工单03-3 工业增强检索工具（封装 03-2 的混合检索能力）。

检索链路：BM25 稀疏检索 + 轻量向量检索（TF-IDF 余弦，生产环境替换为 BGE-M3）→
Reciprocal Rank Fusion（RRF，倒数排名融合）→ 领域重排（Reranker）。
输出 Top-K 证据，供证据融合节点使用。
"""
import math
from typing import Dict, List

from app.data_loader import KnowledgeChunk, get_store, tokenize
from app.models import RetrievalHit


def _normalize(scores: List[float]) -> List[float]:
    """把分数线性缩放到 0~1，便于不同检索器融合与置信度计算。"""
    if not scores:
        return []
    low, high = min(scores), max(scores)
    if high - low < 1e-9:
        return [1.0 for _ in scores]
    return [(s - low) / (high - low) for s in scores]


class HybridRetriever:
    """工业混合检索器。"""

    def __init__(self, chunks: List[KnowledgeChunk] = None):
        self.chunks = chunks if chunks is not None else get_store().kb_chunks
        self.doc_freq: Dict[str, int] = {}
        self.doc_len: List[int] = []
        for chunk in self.chunks:
            self.doc_len.append(len(chunk.tokens))
            for token in set(chunk.tokens):
                self.doc_freq[token] = self.doc_freq.get(token, 0) + 1
        self.avg_len = sum(self.doc_len) / max(1, len(self.doc_len))
        self.total_docs = len(self.chunks)
        # 预先构造向量，避免每次检索重复计算
        self.vectors = [self._tfidf_vector(c.tokens) for c in self.chunks]

    # ---------- 1. BM25 ----------
    def _bm25(self, query_tokens: List[str], index: int, k1: float = 1.5, b: float = 0.75) -> float:
        chunk = self.chunks[index]
        freq: Dict[str, int] = {}
        for token in chunk.tokens:
            freq[token] = freq.get(token, 0) + 1
        score = 0.0
        for token in query_tokens:
            if token not in freq:
                continue
            df = self.doc_freq.get(token, 0)
            idf = math.log(1 + (self.total_docs - df + 0.5) / (df + 0.5))
            tf = freq[token]
            denom = tf + k1 * (1 - b + b * self.doc_len[index] / max(1e-6, self.avg_len))
            score += idf * tf * (k1 + 1) / denom
        return score

    # ---------- 2. 轻量向量检索 ----------
    def _tfidf_vector(self, tokens: List[str]) -> Dict[str, float]:
        freq: Dict[str, int] = {}
        for token in tokens:
            freq[token] = freq.get(token, 0) + 1
        vector = {}
        for token, count in freq.items():
            df = self.doc_freq.get(token, 1)
            idf = math.log(1 + self.total_docs / df)
            vector[token] = (count / max(1, len(tokens))) * idf
        return vector

    @staticmethod
    def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        dot = sum(value * b.get(key, 0.0) for key, value in a.items())
        norm_a = math.sqrt(sum(value * value for value in a.values()))
        norm_b = math.sqrt(sum(value * value for value in b.values()))
        return dot / max(1e-9, norm_a * norm_b)

    # ---------- 3. 重排 ----------
    @staticmethod
    def _rerank_bonus(hit: RetrievalHit, query: str, fault_name: str) -> float:
        """领域重排：章节命中故障码名称、案例/对照表来源时加分。"""
        bonus = 0.0
        text = (hit.section + hit.content).lower()
        if fault_name and fault_name.lower() in text:
            bonus += 0.25
        if "案例" in hit.section:
            bonus += 0.10
        if "对照表" in hit.source:
            bonus += 0.15
        if any(kw in query for kw in ["安全", "LOTO", "停电"]) and "安全" in text:
            bonus += 0.10
        return bonus

    def search(self, query: str, k: int = 3, fault_name: str = "") -> List[RetrievalHit]:
        """执行混合检索，返回 Top-K 证据。"""
        query_tokens = tokenize(query)
        if not self.chunks or not query_tokens:
            return []

        # 3.1 两路召回
        bm25_raw = [self._bm25(query_tokens, i) for i in range(len(self.chunks))]
        query_vec = self._tfidf_vector(query_tokens)
        dense_raw = [self._cosine(query_vec, vec) for vec in self.vectors]

        bm25_norm = _normalize(bm25_raw)
        dense_norm = _normalize(dense_raw)

        # 3.2 RRF 融合：score = Σ 1/(k + rank)，k 取 60（工业检索常用经验值）
        bm25_order = sorted(range(len(bm25_raw)), key=lambda i: bm25_raw[i], reverse=True)
        dense_order = sorted(range(len(dense_raw)), key=lambda i: dense_raw[i], reverse=True)
        rrf: Dict[int, float] = {}
        for rank, index in enumerate(bm25_order):
            rrf[index] = rrf.get(index, 0.0) + 1.0 / (60 + rank + 1)
        for rank, index in enumerate(dense_order):
            rrf[index] = rrf.get(index, 0.0) + 1.0 / (60 + rank + 1)

        # 3.3 初排 + 领域重排
        candidates = sorted(rrf.items(), key=lambda kv: kv[1], reverse=True)[:max(k * 6, 12)]
        hits: List[RetrievalHit] = []
        for index, rrf_score in candidates:
            chunk = self.chunks[index]
            base = 0.5 * bm25_norm[index] + 0.5 * dense_norm[index]
            hit = RetrievalHit(
                doc_id=chunk.doc_id,
                source=chunk.source,
                section=chunk.section,
                content=chunk.content[:600],
                score=round(base, 4),
                bm25_score=round(bm25_norm[index], 4),
                dense_score=round(dense_norm[index], 4),
                rrf_score=round(rrf_score, 6),
            )
            hit.score = round(min(1.0, hit.score + self._rerank_bonus(hit, query, fault_name)), 4)
            hits.append(hit)
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]


_retriever = None


def search_knowledge(query: str, k: int = 3, fault_name: str = "") -> List[RetrievalHit]:
    """全局检索入口：单例复用索引，避免每次请求重建。"""
    global _retriever
    if _retriever is None:
        _retriever = HybridRetriever()
    return _retriever.search(query, k=k, fault_name=fault_name)
