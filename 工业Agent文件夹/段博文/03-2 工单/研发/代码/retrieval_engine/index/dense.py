# -*- coding: utf-8 -*-
"""离线中文向量编码（哈希 n-gram + IDF）。

生产可切换 BGE；演示环境无 GPU/模型权重，使用确定性哈希向量保证可复现。
"""
import hashlib
import math
from collections import Counter
from typing import List

import numpy as np

from .. import config
from ..utils import tokenize


class HashEmbedder:
    """MD5 特征哈希 + sublinear TF + IDF + L2 归一化。"""

    backend = "hash"

    def __init__(self, dim: int = config.EMBEDDING_DIM) -> None:
        self.dim = dim
        self.model_name = f"hash-char-ngram-{dim}"
        self.idf = np.ones(dim, dtype=np.float32)

    def fit(self, texts: List[str]) -> None:
        """统计语料维度文档频率，计算 IDF。"""
        if not texts:
            return
        df = np.zeros(self.dim, dtype=np.float32)
        for text in texts:
            dims = {self._index(tok)[0] for tok in set(tokenize(text))}
            for idx in dims:
                df[idx] += 1
        self.idf = (np.log((len(texts) + 1) / (df + 1)) + 1.0).astype(np.float32)

    def _index(self, token: str):
        """token → (维度, 符号)。"""
        digest = hashlib.md5(token.encode("utf-8")).hexdigest()
        return int(digest[:8], 16) % self.dim, (1.0 if int(digest[8:10], 16) % 2 == 0 else -1.0)

    def encode_one(self, text: str) -> np.ndarray:
        """单条编码。"""
        vec = np.zeros(self.dim, dtype=np.float32)
        for token, cnt in Counter(tokenize(text)).items():
            idx, sign = self._index(token)
            vec[idx] += sign * (1.0 + math.log(cnt)) * float(self.idf[idx])
        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def encode(self, texts: List[str]) -> np.ndarray:
        """批量编码。"""
        return np.vstack([self.encode_one(t) for t in texts]) if texts else np.zeros((0, self.dim))


class DenseIndex:
    """稠密索引：子块或固定块 → 向量矩阵 → 余弦 Top-K。"""

    def __init__(self, chunks: List[dict], embedder=None, use_parent: bool = True) -> None:
        self.chunks = chunks
        self.use_parent = use_parent
        self.embedder = embedder or HashEmbedder()
        texts = [self._text(c) for c in chunks]
        self.embedder.fit(texts)
        self.matrix = np.asarray(self.embedder.encode(texts), dtype=np.float32)

    @staticmethod
    def _text(chunk: dict) -> str:
        """索引文本 = 章节标题 + 正文。

        很多块正文里没有“控制柜”这类限定词，只在章节标题里出现；
        把标题一并编码，才能让“PLC 控制柜温度”这类问题命中正确条目。
        """
        return f"{chunk.get('section', '')} {chunk['text']}".strip()

    def search(self, query: str, topk: int = 30) -> List[dict]:
        """返回 [{chunk, score, rank}]。"""
        if not self.chunks:
            return []
        q = np.asarray(self.embedder.encode_one(query), dtype=np.float32)
        if not np.any(q):
            return []
        scores = self.matrix @ q
        order = np.argsort(-scores)[:topk]
        results = []
        for rank, idx in enumerate(order, start=1):
            chunk = self.chunks[int(idx)]
            results.append({
                "chunk": chunk, "score": round(float(scores[int(idx)]), 6), "rank": rank,
                "parent_id": chunk.get("parent_id", "") if self.use_parent else chunk["chunk_id"],
            })
        return results
