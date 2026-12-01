# -*- coding: utf-8 -*-
"""中文向量化：bge-large-zh-v1.5（transformers 直连）＋ 离线哈希兜底。

说明
----
* 生产/验收默认使用本地中文 Embedding 模型 ``bge-large-zh-v1.5``（1024 维），
  采用 CLS 池化 + L2 归一化；Query 侧追加 bge 官方检索指令。
* 若模型或 torch/transformers 不可用，自动降级为字符 n-gram 哈希向量，
  并在 ``backend_info()`` 中标注 ``hash-fallback``，该结果不得用于效果验收。
* 模型实例进程内单例，避免切块建库与评测阶段重复加载。
"""
from __future__ import annotations

import hashlib
import threading
from typing import Dict, List

import numpy as np

from .config import CONFIG


class BaseEmbedder:
    """向量化接口，便于替换为其他中文模型。"""

    name = "base"
    dim = CONFIG.EMBED_DIM

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        raise NotImplementedError

    def encode_one(self, text: str, is_query: bool = True) -> np.ndarray:
        return self.encode([text], is_query=is_query)[0]

    def backend_info(self) -> Dict[str, str]:
        return {"name": self.name, "dim": str(self.dim)}


class BGEEmbedder(BaseEmbedder):
    """bge-large-zh-v1.5：transformers 直连，CPU 可运行。"""

    name = "bge-large-zh-v1.5"

    def __init__(self, model_path: str = CONFIG.EMBED_MODEL) -> None:
        self.model_path = model_path
        self._tokenizer = None
        self._model = None
        self._torch = None
        self._lock = threading.Lock()

    def _ensure(self):
        """惰性加载模型，首次调用约 3~5 秒；CPU 线程数对齐物理核心。"""
        if self._model is not None:
            return self._model
        import os

        import torch
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(max(1, os.cpu_count() or 4))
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
                encoded = self._tokenizer(
                    batch, padding=True, truncation=True, max_length=384, return_tensors="pt",
                )
                with torch.inference_mode():
                    hidden = model(**encoded).last_hidden_state[:, 0]  # bge 使用 CLS 池化
                    hidden = torch.nn.functional.normalize(hidden, p=2, dim=1)
                out.append(hidden.cpu().numpy().astype(np.float32))
        return np.vstack(out)


class HashingEmbedder(BaseEmbedder):
    """确定性字符哈希向量，仅用于无模型环境的可运行性兜底。"""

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
    """按配置返回单例 Embedder；auto 优先真实中文模型。"""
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
