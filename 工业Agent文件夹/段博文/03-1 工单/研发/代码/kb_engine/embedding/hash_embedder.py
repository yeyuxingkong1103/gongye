# -*- coding: utf-8 -*-
"""离线中文向量编码器（哈希 n-gram）。

在没有 GPU / 无法下载 BGE 权重时，用“分词 + 字 n-gram 哈希”构造稠密向量，
保证演示环境可离线、可复现；配置 `KB_EMBEDDING_BACKEND=bge` 后自动切换
到 `BAAI/bge-small-zh-v1.5`（接口完全一致）。
"""
import hashlib
import math
import re
from collections import Counter
from typing import List

import jieba
import numpy as np

from .. import config

STOPWORDS = {"的", "了", "和", "与", "及", "对", "在", "是", "为", "按", "应", "可", "并", "或", "等"}


class HashEmbedder:
    """基于特征哈希的确定性向量化器。"""

    backend = "hash"

    def __init__(self, dim: int = config.EMBEDDING_DIM) -> None:
        self.dim = dim
        self.model_name = f"hash-char-ngram-{dim}"
        self.idf = np.ones(dim, dtype=np.float32)   # 默认等权；fit 后按语料 IDF 加权

    def fit(self, texts: List[str]) -> None:
        """在语料上统计哈希维度文档频率，计算 IDF，降低“通用词”权重。"""
        if not texts:
            return
        df = np.zeros(self.dim, dtype=np.float32)
        for text in texts:
            dims = {self._index(tok)[0] for tok in set(self._tokens(text))}
            for idx in dims:
                df[idx] += 1
        self.idf = (np.log((len(texts) + 1) / (df + 1)) + 1.0).astype(np.float32)

    @staticmethod
    def _tokens(text: str) -> List[str]:
        """分词 + 中文二元字组 + 英文/数字编码（保留 ERR04、KM1 等短码）。"""
        text = (text or "").lower()
        tokens = [w for w in jieba.lcut(text) if w.strip() and w not in STOPWORDS]
        for seq in re.findall(r"[\u4e00-\u9fa5]{2,}", text):
            tokens.extend(seq[i:i + 2] for i in range(len(seq) - 1))
        tokens.extend(re.findall(r"[a-z]{1,6}\d{1,4}|\d+\.?\d*[a-z]+", text))
        return tokens

    def _index(self, token: str):
        """token → (维度索引, 符号)，用 MD5 保证跨进程稳定。"""
        digest = hashlib.md5(token.encode("utf-8")).hexdigest()
        idx = int(digest[:8], 16) % self.dim
        sign = 1.0 if int(digest[8:10], 16) % 2 == 0 else -1.0
        return idx, sign

    def encode_one(self, text: str) -> np.ndarray:
        """单条文本向量：sublinear TF + L2 归一化。"""
        vec = np.zeros(self.dim, dtype=np.float32)
        counts = Counter(self._tokens(text))
        for token, cnt in counts.items():
            idx, sign = self._index(token)
            vec[idx] += sign * (1.0 + math.log(cnt)) * float(self.idf[idx])
        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def encode(self, texts: List[str]) -> np.ndarray:
        """批量编码，返回 [N, dim] 矩阵。"""
        return np.vstack([self.encode_one(t) for t in texts]) if texts else np.zeros((0, self.dim))
