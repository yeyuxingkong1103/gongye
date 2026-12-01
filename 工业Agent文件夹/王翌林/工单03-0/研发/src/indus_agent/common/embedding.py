# -*- coding: utf-8 -*-
"""中文向量化（bge-large-zh-v1.5）与离线哈希兜底。"""
from __future__ import annotations

import hashlib
import threading
from typing import List

import numpy as np

from .config import CONFIG


class BaseEmbedder:
    dim: int = CONFIG.EMBED_DIM
    name: str = "base"

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        raise NotImplementedError

    def encode_one(self, text: str, is_query: bool = True) -> np.ndarray:
        return self.encode([text], is_query=is_query)[0]


class BGEEmbedder(BaseEmbedder):
    """sentence-transformers 版 bge，CPU 可用；内部串行化避免并发竞态。"""

    def __init__(self, model_name: str = CONFIG.EMBED_MODEL) -> None:
        self.model_name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _ensure(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        return self._model

    def warmup(self) -> None:
        with self._lock:
            self._ensure().encode(["预热"], normalize_embeddings=True, show_progress_bar=False)

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        payload = list(texts)
        if is_query:
            payload = [CONFIG.BGE_QUERY_INSTRUCTION + t for t in payload]
        with self._lock:
            vecs = self._ensure().encode(
                payload, batch_size=CONFIG.EMBED_BATCH, normalize_embeddings=True,
                convert_to_numpy=True, show_progress_bar=False,
            )
        return np.asarray(vecs, dtype=np.float32)


class HashingEmbedder(BaseEmbedder):
    """确定性字符哈希向量：仅用于单元测试/离线可运行性，不用于效果验收。"""

    name = "hash-fallback"

    def __init__(self, dim: int = CONFIG.EMBED_DIM) -> None:
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        text = "".join(text.split())
        for n in (1, 2):
            for i in range(max(1, len(text) - n + 1)):
                h = int(hashlib.md5(text[i:i + n].encode("utf-8")).hexdigest(), 16)
                vec[h % self.dim] += 1.0
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm else vec

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        return np.vstack([self._vec(t) for t in texts]).astype(np.float32)


def build_embedder(backend: str = CONFIG.EMBED_BACKEND) -> BaseEmbedder:
    if backend == "hash":
        return HashingEmbedder()
    return BGEEmbedder()
