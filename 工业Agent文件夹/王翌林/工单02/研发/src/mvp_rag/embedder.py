# -*- coding: utf-8 -*-
"""文本向量化。

基线要求：通用开源中文嵌入模型 BAAI/bge-large-zh-v1.5，维度 1024。
本模块提供：
  * BGEEmbedder —— 真正调用 sentence-transformers 加载 bge 模型；
  * HashingEmbedder —— 纯离线确定性兜底（仅在 bge 无法下载/加载时使用，
    默认不启用，绝不用于验收数据造假）。

统一使用 L2 归一化，使内积等价于余弦相似度。
"""
import hashlib
import threading
from typing import List

import numpy as np

from .config import Config


class BaseEmbedder:
    """向量化基类。"""

    dim: int = Config.EMBED_DIM
    name: str = "base"

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        raise NotImplementedError

    def encode_one(self, text: str, is_query: bool = False) -> np.ndarray:
        return self.encode([text], is_query=is_query)[0]


class BGEEmbedder(BaseEmbedder):
    """sentence-transformers 版 bge-large-zh-v1.5。

    参数：
        model_name: 模型名或本地路径，默认 CONFIG.EMBED_MODEL。
        device: "cpu" 或 "cuda"；本机无 CUDA 时自动回退 cpu。
        use_instruction: 是否给 query 加 bge 官方检索指令前缀。
    """

    name = "bge-large-zh-v1.5"

    def __init__(
        self,
        model_name: str = Config.EMBED_MODEL,
        device: str = "cpu",
        use_instruction: bool = Config.USE_QUERY_INSTRUCTION,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.use_instruction = use_instruction
        self._model = None
        # 串行化模型加载与推理：避免多线程并发 .to(device) 触发 meta tensor 错误，
        # 同时避免 CPU 推理线程争抢导致时延急剧放大。
        self._lock = threading.Lock()

    def _ensure_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # 延迟导入

            self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    def warmup(self) -> None:
        """在主线程预加载模型，避免并发首次调用时重复初始化。"""
        with self._lock:
            self._ensure_model().encode(["预热"], normalize_embeddings=True, show_progress_bar=False)

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        payload = list(texts)
        if is_query and self.use_instruction:
            payload = [Config.BGE_QUERY_INSTRUCTION + t for t in payload]
        with self._lock:
            model = self._ensure_model()
            vecs = model.encode(
                payload,
                batch_size=Config.EMBED_BATCH,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return np.asarray(vecs, dtype=np.float32)


class HashingEmbedder(BaseEmbedder):
    """确定性字符 n-gram 哈希向量（离线兜底，仅作可运行性保障）。

    采用中文友好的一元/二元字符哈希到 1024 维，再做 L2 归一化。
    不具备语义能力，**不可用于"纯向量基线"验收结论**。
    """

    name = "hash-fallback"

    def __init__(self, dim: int = Config.EMBED_DIM, ngram: int = 2) -> None:
        self.dim = dim
        self.ngram = ngram

    def _vec(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        text = "".join(text.split())
        if not text:
            return vec
        for n in (1, self.ngram):
            for i in range(0, max(1, len(text) - n + 1)):
                gram = text[i : i + n]
                h = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16)
                vec[h % self.dim] += 1.0
        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def encode(self, texts: List[str], is_query: bool = False) -> np.ndarray:
        return np.vstack([self._vec(t) for t in texts]).astype(np.float32)


def build_embedder(backend: str = Config.EMBED_BACKEND) -> BaseEmbedder:
    """按配置构建向量化后端，默认 bge。"""
    if backend == "hash":
        return HashingEmbedder()
    return BGEEmbedder()
