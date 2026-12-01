# -*- coding: utf-8 -*-
"""Embedding：默认使用离线可复现的 1024 维哈希字符 n-gram 向量；
若环境存在 BAAI/bge-large-zh-v1.5 且设置 USE_BGE=1，则自动切换为真实模型。"""
import os, hashlib, math
import numpy as np

DIM = 1024


def _hash_idx(token: str):
    h = hashlib.md5(token.encode("utf-8")).digest()
    idx = int.from_bytes(h[:4], "little") % DIM
    sign = 1.0 if h[4] % 2 == 0 else -1.0
    return idx, sign


class HashingEmbedder:
    """确定性、零依赖的字符 1~3 gram 哈希向量，用于离线复现与基线对照。"""

    name = "offline-hash-char-ngram-1024"

    def encode(self, text: str):
        vec = np.zeros(DIM, dtype=np.float32)
        t = text.replace(" ", "")
        for n in (1, 2, 3):
            for i in range(max(0, len(t) - n + 1)):
                idx, sign = _hash_idx(t[i:i + n])
                vec[idx] += sign / n
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec /= norm
        return vec

    def encode_batch(self, texts):
        return np.vstack([self.encode(t) for t in texts]) if texts else np.zeros((0, DIM), np.float32)


class BGEEmbedder:
    name = "BAAI/bge-large-zh-v1.5"

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer("BAAI/bge-large-zh-v1.5")

    def encode(self, text):
        v = self.model.encode(text, normalize_embeddings=True)
        return np.asarray(v, dtype=np.float32)

    def encode_batch(self, texts):
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


def get_embedder():
    if os.environ.get("USE_BGE") == "1":
        try:
            return BGEEmbedder()
        except Exception:
            pass
    return HashingEmbedder()


def cosine(a, b):
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(np.dot(a, b) / (na * nb)) if na and nb else 0.0
