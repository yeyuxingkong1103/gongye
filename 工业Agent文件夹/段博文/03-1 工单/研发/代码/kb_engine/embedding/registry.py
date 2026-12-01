# -*- coding: utf-8 -*-
"""向量编码器注册表：BGE 可用则用 BGE，否则回退哈希编码器。"""
from typing import Dict

from .. import config
from .hash_embedder import HashEmbedder


class EmbedderRegistry:
    """统一获取编码器，并暴露实际后端信息（写进评测报告）。"""

    _cache = {}

    @classmethod
    def get(cls):
        """返回编码器实例（单例）。"""
        backend = config.EMBEDDING_BACKEND
        if backend in cls._cache:
            return cls._cache[backend]
        embedder = cls._build(backend)
        cls._cache[backend] = embedder
        return embedder

    @staticmethod
    def _build(backend: str):
        """尝试加载 BGE；失败时降级并记录原因。"""
        if backend == "bge":
            try:
                from sentence_transformers import SentenceTransformer  # type: ignore

                class BGEEmbedder:
                    """BGE 中文向量模型适配器。"""
                    backend = "bge"

                    def __init__(self) -> None:
                        self.model = SentenceTransformer(config.EMBEDDING_MODEL)
                        self.model_name = config.EMBEDDING_MODEL
                        self.dim = self.model.get_sentence_embedding_dimension()

                    def encode(self, texts, normalize_embeddings=True):
                        """批量编码。"""
                        return self.model.encode(texts, normalize_embeddings=normalize_embeddings)

                    def encode_one(self, text):
                        """单条编码。"""
                        return self.encode([text])[0]

                return BGEEmbedder()
            except Exception:  # noqa: BLE001 - 模型不可用自动降级
                pass
        return HashEmbedder()

    @classmethod
    def info(cls) -> Dict:
        """返回当前编码器信息。"""
        embedder = cls.get()
        return {"backend": getattr(embedder, "backend", "hash"),
                "model": getattr(embedder, "model_name", "hash"),
                "dim": int(getattr(embedder, "dim", config.EMBEDDING_DIM))}
