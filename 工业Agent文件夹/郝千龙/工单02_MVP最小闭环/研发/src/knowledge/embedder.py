# -*- coding: utf-8 -*-
"""中文向量化模块。

主方案：BAAI/bge-large-zh-v1.5（1024 维，余弦相似度）。
兜底方案：字符 n-gram 哈希向量（完全离线、零依赖），仅用于模型不可用时的
可运行性保障；实际后端会写入索引清单并在检索响应中如实标注，绝不伪装成 BGE。

同时实现：
* 磁盘缓存（文本哈希 -> 向量），避免重复计算；
* Embedding Token / 耗时统计，用于工单 03-2 的成本评估。
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np


class HashingEmbedder:
    """离线兜底向量器：字符 2-3 gram 哈希到固定维度，L2 归一化。"""

    backend = "hashing-fallback"

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        for n in (2, 3):
            for i in range(max(0, len(text) - n + 1)):
                gram = text[i:i + n]
                h = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16)
                vec[h % self.dim] += 1.0
        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def encode(self, texts: List[str], batch_size: int = 16) -> np.ndarray:
        return np.vstack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)


class BGEEmbedder:
    """BGE 中文向量模型封装（sentence-transformers）。"""

    backend = "bge"

    def __init__(self, model_name: str, dim: int, normalize: bool = True) -> None:
        import os
        # 私有化环境默认离线加载本地缓存，避免请求外网导致启动挂起；
        # 需要联网拉取模型时设置 IA_ALLOW_MODEL_DOWNLOAD=1。
        local_only = os.getenv("IA_ALLOW_MODEL_DOWNLOAD", "0") != "1"
        if local_only:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer  # 延迟导入，减少启动开销
        self.model = SentenceTransformer(model_name, device="cpu", local_files_only=local_only)
        self.dim = dim
        self.normalize = normalize

    def encode(self, texts: List[str], batch_size: int = 16) -> np.ndarray:
        vectors = self.model.encode(
            texts, batch_size=batch_size, normalize_embeddings=self.normalize,
            show_progress_bar=False, convert_to_numpy=True,
        )
        return np.asarray(vectors, dtype=np.float32)


class Embedder:
    """统一向量化入口：负责模型选择、缓存、成本统计。"""

    QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："

    def __init__(self, cfg: Dict, cache_file: str | Path) -> None:
        self.cfg = cfg
        self.cache_file = Path(cache_file)
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.dim = int(cfg.get("dim", 1024))
        self.batch_size = int(cfg.get("batch_size", 16))
        self._cache: Dict[str, np.ndarray] = self._load_cache()
        self.backend = "unknown"
        wanted = cfg.get("backend", "bge")
        if wanted == "bge":
            try:
                self._impl = BGEEmbedder(cfg.get("model_name", "BAAI/bge-large-zh-v1.5"),
                                         self.dim, bool(cfg.get("normalize", True)))
                self.backend = "bge"
            except Exception as exc:                       # noqa: BLE001
                print(f"[Embedder] BGE 加载失败，降级为 hashing: {exc}")
                self._impl = HashingEmbedder(self.dim)
                self.backend = "hashing-fallback"
        else:
            self._impl = HashingEmbedder(self.dim)
            self.backend = "hashing-fallback"
        self.total_tokens = 0
        self.total_ms = 0.0

    # ------------------------- 缓存 -------------------------
    def _load_cache(self) -> Dict[str, np.ndarray]:
        if not self.cache_file.exists():
            return {}
        try:
            data = np.load(self.cache_file, allow_pickle=False)
            return {k: data[k] for k in data.files}
        except Exception:                                  # noqa: BLE001
            return {}

    def save_cache(self) -> None:
        if not self._cache:
            return
        np.savez_compressed(self.cache_file, **self._cache)

    @staticmethod
    def _key(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    # ------------------------- 向量化 -------------------------
    def encode(self, texts: List[str], use_query_prefix: bool = False) -> np.ndarray:
        """批量向量化，命中缓存直接复用；返回 (N, dim) float32。"""
        t0 = time.perf_counter()
        outputs: List[np.ndarray | None] = [None] * len(texts)
        missing: List[Tuple[int, str]] = []
        for idx, text in enumerate(texts):
            key = self._key(("Q:" if use_query_prefix else "D:") + text)
            if key in self._cache:
                outputs[idx] = self._cache[key]
            else:
                missing.append((idx, text))
        if missing:
            payload = [(self.QUERY_PREFIX + t) if use_query_prefix else t for _, t in missing]
            vectors = self._impl.encode(payload, self.batch_size)
            for (idx, text), vec in zip(missing, vectors):
                key = self._key(("Q:" if use_query_prefix else "D:") + text)
                self._cache[key] = vec
                outputs[idx] = vec
        self.total_ms += (time.perf_counter() - t0) * 1000
        # Token 成本估算：中文按字符数近似
        self.total_tokens += sum(len(t) for t in texts)
        return np.vstack([o for o in outputs if o is not None]).astype(np.float32)

    def encode_query(self, text: str) -> np.ndarray:
        return self.encode([text], use_query_prefix=True)[0]

    def clear_cache(self) -> None:
        """清空向量缓存（评测对照/模型切换时使用）。"""
        self._cache.clear()

    def cost_report(self) -> Dict:
        return {
            "backend": self.backend,
            "dim": self.dim,
            "embedding_tokens": self.total_tokens,
            "embedding_ms": round(self.total_ms, 2),
            "cache_entries": len(self._cache),
        }
