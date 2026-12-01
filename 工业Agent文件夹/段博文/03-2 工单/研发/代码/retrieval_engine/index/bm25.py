# -*- coding: utf-8 -*-
"""BM25 稀疏索引：补足 Dense 对型号、故障码、编号不敏感的问题。

BM25 公式：
    score(q,d) = Σ IDF(t) * (tf*(k1+1)) / (tf + k1*(1-b+b*|d|/avgdl))
其中 IDF(t) = ln(1 + (N-n(t)+0.5)/(n(t)+0.5))
"""
import math
from collections import Counter, defaultdict
from typing import Dict, List

from ..utils import tokenize


class BM25Index:
    """纯 Python BM25，带工业编码精确匹配加权。"""

    def __init__(self, chunks: List[dict], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1, self.b = k1, b
        # 索引“章节标题 + 正文”：标题里的限定词（如“三、PLC 控制柜”）是强区分信号
        self.docs_tokens = [tokenize(f"{c.get('section', '')} {c['text']}") for c in chunks]
        self.doc_len = [len(t) for t in self.docs_tokens]
        self.avgdl = sum(self.doc_len) / max(len(self.doc_len), 1)
        self.tf = [Counter(tokens) for tokens in self.docs_tokens]
        df = defaultdict(int)
        for tokens in self.docs_tokens:
            for token in set(tokens):
                df[token] += 1
        n = max(len(chunks), 1)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def search(self, query: str, topk: int = 30, entities: List[str] = None) -> List[dict]:
        """BM25 打分；查询中的实体码命中时额外加权。"""
        q_tokens = [t for t in tokenize(query) if t in self.idf]
        if not q_tokens:
            return []
        entities = [e.lower() for e in (entities or [])]
        scores = []
        for i, tf in enumerate(self.tf):
            score = 0.0
            for token in q_tokens:
                freq = tf.get(token, 0)
                if not freq:
                    continue
                denom = freq + self.k1 * (1 - self.b + self.b * self.doc_len[i] / max(self.avgdl, 1))
                score += self.idf[token] * freq * (self.k1 + 1) / denom
            text_lower = self.chunks[i]["text"].lower()
            exact_hits = sum(1 for e in entities if e and e in text_lower)
            if exact_hits:
                score *= 1.0 + 0.9 * exact_hits       # 型号/故障码命中直接加权
            if score > 0:
                scores.append((score, i))
        scores.sort(reverse=True)
        return [{"chunk": self.chunks[i], "score": round(float(s), 6), "rank": rank,
                 "parent_id": self.chunks[i].get("parent_id", "")}
                for rank, (s, i) in enumerate(scores[:topk], start=1)]
