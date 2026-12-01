"""嵌入器（工单02/03-1/03-2）。

主模型：BAAI/bge-large-zh-v1.5（1024 维，工单02 指定）。
离线兜底：当模型不可下载/无网络时，自动降级为本地 sklearn TfidfVectorizer（char_wb n-gram，1024 维），
拟合后的向量器持久化到 data/kb/tfidf_vectorizer.pkl，保证构建与评测跨进程向量一致、结果可复现。
仅用于单机演示；生产必须用 BGE，已在日志与 manifest 标注。
"""
from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："


def _local_model_path(rel: str) -> str | None:
    """若项目内已下载本地权重（私有化/离线部署），返回绝对路径；否则 None 走模型名下载。"""
    p = settings.project_root / rel
    return str(p) if p.exists() else None


class Embedder:
    dim: int = 1024

    def embed(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class BGEEmbedder(Embedder):
    def __init__(self, model_name: str | None = None, dim: int = 1024) -> None:
        from sentence_transformers import SentenceTransformer  # 延迟导入
        self.dim = dim
        model_path = _local_model_path("data/models/bge-large-zh-v1.5") or \
            model_name or settings.embedding.get("model", "BAAI/bge-large-zh-v1.5")
        self.model = SentenceTransformer(model_path, device=settings.embedding.get("device", "cpu"))
        logger.info("BGE 嵌入模型加载: %s (dim=%d)", model_path, dim)

    def _encode(self, texts: list[str]) -> np.ndarray:
        vecs = self.model.encode(texts, batch_size=settings.embedding.get("batch_size", 32),
                                 normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vecs, dtype=np.float32)

    def embed(self, texts: list[str]) -> np.ndarray:
        return self._encode(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([QUERY_INSTRUCTION + text])[0]


class TfidfEmbedder(Embedder):
    """sklearn TfidfVectorizer 离线嵌入（确定性、可持久化、跨进程一致）。"""

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim
        self._vect = None

    @property
    def _persist_path(self) -> Path:
        return settings.kb_dir / "tfidf_vectorizer.pkl"

    def fit(self, texts: Iterable[str]) -> TfidfEmbedder:
        from sklearn.feature_extraction.text import TfidfVectorizer
        docs = [t for t in texts if t]
        # max_features 须足够大以保留 ERR04/KM1/IGBT/FF450R12KE4 等罕见但关键的故障码与备件 n-gram，
        # 否则 top-N 按文档频次截断会丢弃这些精确信号，导致 exact_code 稠密检索命中为 0。
        maxf = settings.embedding.get("tfidf_max_features", 16384)
        self._vect = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4),
                                     max_features=maxf, sublinear_tf=True, min_df=1)
        self._vect.fit(docs)
        self.dim = len(self._vect.vocabulary_)
        try:
            import joblib
            joblib.dump(self._vect, self._persist_path)
        except Exception as e:  # noqa: BLE001
            logger.warning("TF-IDF 向量器持久化失败: %s", e)
        logger.info("TF-IDF 嵌入器拟合完成：%d 文档, vocab=%d（离线兜底，已持久化）", len(docs), self.dim)
        return self

    def _load(self) -> bool:
        if self._persist_path.exists():
            try:
                import joblib
                self._vect = joblib.load(self._persist_path)
                self.dim = len(self._vect.vocabulary_)
                return True
            except Exception as e:  # noqa: BLE001
                logger.warning("加载持久化 TF-IDF 向量器失败: %s", e)
        return False

    def embed(self, texts: list[str]) -> np.ndarray:
        if self._vect is None and not self._load():
            return np.zeros((len(texts), self.dim), dtype=np.float32)
        mat = self._vect.transform(texts)  # 已 L2 归一化
        return np.asarray(mat.todense(), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


_singleton: Embedder | None = None


def get_embedder(corpus_texts: list[str] | None = None) -> Embedder:
    """获取嵌入器：优先 BGE；失败则用 TF-IDF 兜底（优先加载已持久化的向量器，保证跨进程一致）。"""
    global _singleton
    if _singleton is not None:
        return _singleton
    force_tfidf = os.environ.get("FORCE_TFIDF", "").lower() in ("1", "true", "yes")
    fallback_ok = settings.embedding.get("fallback_tfidf", True)

    def _make_tfidf() -> TfidfEmbedder:
        emb = TfidfEmbedder(dim=settings.embedding.get("dim", 1024))
        if corpus_texts:
            emb.fit(corpus_texts)
        else:
            emb._load()
        return emb

    if force_tfidf:
        _singleton = _make_tfidf()
        logger.warning("已使用 TF-IDF 离线嵌入（FORCE_TFIDF=1），是否已拟合: %s", _singleton._vect is not None)
        return _singleton
    if not fallback_ok:
        _singleton = BGEEmbedder()
        return _singleton
    try:
        _singleton = BGEEmbedder()
        return _singleton
    except Exception as e:  # noqa: BLE001
        logger.warning("BGE 嵌入模型不可用，降级 TF-IDF 离线嵌入: %s", e)
        _singleton = _make_tfidf()
        return _singleton


def reset_embedder() -> None:
    global _singleton
    _singleton = None
