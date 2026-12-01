# -*- coding: utf-8 -*-
"""BM25 关键词检索（工业短码精检）。

针对工业场景的特殊处理：
1. 使用 jieba 分词，同时把 ERR04 / KM1 / QF2 / SP-INV-IGBT-03 等短码作为独立 token；
2. 建立"故障码 -> Chunk"倒排表，支撑精确查询；
3. 对短码/物料码命中的结果给予显式加权，避免被通用词淹没。
"""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

import jieba
from rank_bm25 import BM25Okapi

from src.core.models import Chunk

TOKEN_RE = re.compile(r"[A-Z]{2,}-?[A-Z0-9-]*\d+[A-Z0-9-]*|ERR\d{2,3}|[A-Za-z0-9]+|[\u4e00-\u9fa5]+")
CODE_RE = re.compile(r"\b(ERR\d{2,3}|QF\d+|KM\d+|FR\d+|BF|SP-[A-Z0-9-]+)\b")


class BM25Index:
    """以 Chunk 为文档单元的 BM25 索引。"""

    def __init__(self) -> None:
        self.chunks: List[Chunk] = []
        self._bm25: BM25Okapi | None = None
        self._inverted: Dict[str, List[int]] = {}
        self._tokens: List[List[str]] = []

    @staticmethod
    def tokenize(text: str) -> List[str]:
        """分词：优先保留短码，中文走 jieba 精确模式。"""
        upper = text.upper()
        codes = CODE_RE.findall(upper)
        words = [w for w in jieba.lcut_for_search(text) if w.strip()]
        tokens = [c.lower() for c in codes] + [w.lower() for w in words]
        return tokens or ["_empty_"]

    def build(self, chunks: List[Chunk]) -> Dict[str, int]:
        self.chunks = list(chunks)
        self._tokens = [self.tokenize(c.text) for c in self.chunks]
        self._bm25 = BM25Okapi(self._tokens) if self._tokens else None
        self._inverted = {}
        for idx, chunk in enumerate(self.chunks):
            key = (chunk.fault_code or "").upper()
            if key:
                self._inverted.setdefault(key, []).append(idx)
            for comp in re.findall(r"\b(QF\d+|KM\d+|FR\d+|BF)\b", chunk.text.upper()):
                self._inverted.setdefault(comp, []).append(idx)
        return {"documents": len(self.chunks), "codes": len(self._inverted)}

    def search(self, query: str, top_k: int = 20, code_boost: float = 3.0) -> List[Tuple[Chunk, float]]:
        """返回 Top-K；查询中的精确短码命中者获得显式加分。"""
        if not self._bm25 or not self.chunks:
            return []
        tokens = self.tokenize(query)
        scores = self._bm25.get_scores(tokens)
        query_codes = {c.upper() for c in CODE_RE.findall(query.upper())}
        for code in query_codes:
            for idx in self._inverted.get(code, []):
                scores[idx] += code_boost * (scores.max() if scores.max() > 0 else 1.0)
        order = scores.argsort()[::-1][:top_k]
        return [(self.chunks[i], float(scores[i])) for i in order if scores[i] > 0]

    def exact_code_hits(self, query: str) -> List[Chunk]:
        """精确短码查询：直接返回倒排命中的 Chunk（用于保护机制）。"""
        hits: List[Chunk] = []
        seen = set()
        for code in {c.upper() for c in CODE_RE.findall(query.upper())}:
            for idx in self._inverted.get(code, []):
                chunk = self.chunks[idx]
                if chunk.chunk_id not in seen:
                    seen.add(chunk.chunk_id)
                    hits.append(chunk)
        return hits
