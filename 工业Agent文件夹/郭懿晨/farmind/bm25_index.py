"""BM25 关键词检索。

针对工业短代码（ERR04、KM1、QF2、BF、SP-INV-IGBT-03）精确匹配设计：
建立倒排索引，并对「查询中出现的工业代码」在命中块上额外加权，缓解
纯向量检索把 ERR04 误判为 ERR02 的语义漂移缺陷。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from rank_bm25 import BM25Okapi

from .models import Chunk
from .text import tokenize

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")


class BM25Index:
    """基于 rank_bm25 的倒排检索，接口与 VectorStore.search 对齐。"""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._chunks: List[Chunk] = []
        self._corpus_tokens: List[List[str]] = []
        self._bm25: Optional[BM25Okapi] = None
        self._code_index: Dict[str, List[int]] = {}  # 工业代码 -> chunk 下标

    def build(self, chunks: List[Chunk]) -> "BM25Index":
        """建索引：分词、构建 BM25 与代码倒排。"""
        self._chunks = list(chunks)
        self._corpus_tokens = [tokenize(c.content) for c in self._chunks]
        self._bm25 = BM25Okapi(self._corpus_tokens, k1=self.k1, b=self.b) if self._chunks else None
        self._code_index = {}
        for idx, chunk in enumerate(self._chunks):
            for code in set(CODE_PATTERN.findall(chunk.content)):
                self._code_index.setdefault(code.upper(), []).append(idx)
        return self

    def search(self, query: str, top_k: int = 20, code_boost: float = 2.5) -> List[Tuple[Chunk, float]]:
        """检索：BM25 分数 + 精确代码命中加权，返回 [(Chunk, score)] 降序。"""
        if not self._bm25 or not self._chunks:
            return []
        tokens = tokenize(query)
        base_scores = list(self._bm25.get_scores(tokens))
        # 精确代码加权：查询中的代码若在块中出现，显著抬高该块分数
        query_codes = {c.upper() for c in CODE_PATTERN.findall(query)}
        for code in query_codes:
            for idx in self._code_index.get(code, []):
                base_scores[idx] += code_boost * (max(base_scores) + 1.0)
        ranked = sorted(
            ((self._chunks[i], float(base_scores[i])) for i in range(len(self._chunks))),
            key=lambda x: x[1], reverse=True,
        )
        return ranked[:top_k]

    def exact_code_hits(self, query: str) -> List[str]:
        """返回查询中能在索引里找到的工业代码（用于可解释性）。"""
        query_codes = {c.upper() for c in CODE_PATTERN.findall(query)}
        return sorted(code for code in query_codes if code in self._code_index)
