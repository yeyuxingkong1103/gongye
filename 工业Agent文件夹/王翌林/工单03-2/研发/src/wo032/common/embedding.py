# -*- coding: utf-8 -*-
"""Query 向量化（bge-large-zh-v1.5，与工单03-1同模型）与 Token 计费统计。

* 文档向量直接复用 03-1 已落库的 NPZ，避免重复建库；
* Query 侧追加 bge 官方检索指令，CLS 池化 + L2 归一化；
* ``count_tokens`` 使用同一分词器统计 Embedding Token，无模型时按字符估算，
  用于成本管理与"有/无缓存"对比，不参与召回打分。
"""
from __future__ import annotations

import hashlib
import threading
from typing import Dict, List

import numpy as np

from .config import CONFIG


class BaseEmbedder:
    name = "base"
    dim = CONFIG.EMBED_DIM

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        raise NotImplementedError

    def encode_one(self, text: str, is_query: bool = True) -> np.ndarray:
        return self.encode([text], is_query=is_query)[0]

    def count_tokens(self, texts: List[str], is_query: bool = False) -> int:
        """Embedding 输入 Token 数（含 Query 指令前缀）。"""
        payload = [CONFIG.BGE_QUERY_INSTRUCTION + t for t in texts] if is_query else list(texts)
        return sum(max(1, int(len(t) * 0.7)) for t in payload)

    def backend_info(self) -> Dict[str, str]:
        return {"name": self.name, "dim": str(self.dim)}


class BGEEmbedder(BaseEmbedder):
    name = "bge-large-zh-v1.5"

    def __init__(self, model_path: str = CONFIG.EMBED_MODEL) -> None:
        self.model_path = model_path
        self._tokenizer = None
        self._model = None
        self._torch = None
        self._lock = threading.Lock()

    def _ensure(self):
        if self._model is not None:
            return self._model
        import os

        import torch
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(CONFIG.TORCH_THREADS)
        self._torch = torch
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_path)
        self._model = AutoModel.from_pretrained(self.model_path)
        self._model.eval()
        return self._model

    def warmup(self) -> None:
        self.encode(["预热"])

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        payload = [CONFIG.BGE_QUERY_INSTRUCTION + t for t in texts] if is_query else list(texts)
        with self._lock:
            model = self._ensure()
            torch = self._torch
            out: List[np.ndarray] = []
            for start in range(0, len(payload), CONFIG.EMBED_BATCH):
                batch = payload[start:start + CONFIG.EMBED_BATCH]
                encoded = self._tokenizer(batch, padding=True, truncation=True,
                                          max_length=384, return_tensors="pt")
                with torch.inference_mode():
                    hidden = model(**encoded).last_hidden_state[:, 0]
                    hidden = torch.nn.functional.normalize(hidden, p=2, dim=1)
                out.append(hidden.cpu().numpy().astype(np.float32))
        return np.vstack(out)

    def count_tokens(self, texts: List[str], is_query: bool = False) -> int:
        payload = [CONFIG.BGE_QUERY_INSTRUCTION + t for t in texts] if is_query else list(texts)
        with self._lock:
            self._ensure()
            total = 0
            for text in payload:
                total += len(self._tokenizer(text, truncation=True, max_length=512)["input_ids"])
            return total


class HashingEmbedder(BaseEmbedder):
    name = "hash-fallback"

    def __init__(self, dim: int = CONFIG.EMBED_DIM) -> None:
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        text = "".join(text.split())
        for n in (1, 2):
            for i in range(max(1, len(text) - n + 1)):
                digest = hashlib.md5(text[i:i + n].encode("utf-8")).hexdigest()
                vec[int(digest, 16) % self.dim] += 1.0
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm else vec

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self._vec(t) for t in texts]).astype(np.float32)


_MODEL_CACHE: Dict[str, BaseEmbedder] = {}
_CACHE_LOCK = threading.Lock()


def build_embedder(backend: str = CONFIG.EMBED_BACKEND) -> BaseEmbedder:
    key = backend or "auto"
    with _CACHE_LOCK:
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]
        embedder: BaseEmbedder
        if backend == "hash":
            embedder = HashingEmbedder()
        else:
            try:
                embedder = BGEEmbedder()
                embedder.encode(["连通性探测"])
            except Exception:
                embedder = HashingEmbedder()
        _MODEL_CACHE[key] = embedder
        return embedder
