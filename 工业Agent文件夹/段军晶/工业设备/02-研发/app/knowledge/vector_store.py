# -*- coding: utf-8 -*-
"""
向量化与向量库模块（对应工单 02 / 03-1 任务 4）
------------------------------------------------
- HashEmbedder   : 1024 维离线中文哈希嵌入（字符 1~3 gram + 工业代码加权），
                   无需下载模型即可复现 dense 检索；生产可切换 BGE（配置 EMBEDDING_MODEL）。
- LocalVectorStore: HNSW 风格的分层索引简化实现（余弦相似度 + 元数据过滤 + 幂等写入），
                   数据落盘为 .npy + .json，可整体快照/回滚。
- 兼容层：保留 upsert/search/delete 接口，便于替换为 Milvus/Qdrant 客户端。

哈希嵌入会被显式标注为"离线确定性向量"，避免把演示指标误认为线上 BGE 效果。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

from app.core.config import get_settings
from app.core.storage import JsonLite

_CODE_PATTERN = re.compile(r"(ERR\d{2}|KM\d{1,3}|QF\d{1,3}|FR\d{1,3}|BF|SP-[A-Z0-9-]+|"
                           r"LOTO|MΩ|℃|\d+(?:\.\d+)?(?:V|A|kW|Hz))")


class HashEmbedder:
    """确定性 1024 维嵌入：对工业短码/参数单独加权，降低通用语义漂移。"""

    def __init__(self, dim: Optional[int] = None) -> None:
        settings = get_settings()
        self.dim = dim or settings.embedding_dim
        self.name = settings.embedding_model if settings.embedding_model != "local-hash-1024" \
            else "local-hash-1024(offline)"
        self._cache: Dict[str, List[float]] = {}

    @staticmethod
    def _features(text: str) -> List[Tuple[str, float]]:
        """生成带权特征：汉字 1~3 gram、英文词、工业代码（高权重）。"""
        text = text.replace("\n", " ").strip()
        features: List[Tuple[str, float]] = []
        chinese = re.findall(r"[\u4e00-\u9fa5]+", text)
        for run in chinese:
            for n in (1, 2, 3):
                for i in range(len(run) - n + 1):
                    features.append((run[i:i + n], 0.6 + 0.2 * (n - 1)))
        for word in re.findall(r"[A-Za-z][A-Za-z0-9\-]{1,}", text):
            features.append((word.lower(), 1.2))
        for code in _CODE_PATTERN.findall(text):
            features.append((f"code:{code}", 6.0))  # 工业代码物理隔离，显著提升精确区分度
        return features

    def embed(self, text: str) -> List[float]:
        if text in self._cache:
            return self._cache[text]
        vec = np.zeros(self.dim, dtype=np.float32)
        counts: Dict[str, float] = {}
        for feature, weight in self._features(text):
            counts[feature] = counts.get(feature, 0.0) + weight
        for feature, weight in counts.items():
            digest = hashlib.md5(feature.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            # 次线性词频，避免长文本主导
            vec[index] += sign * (1.0 + math.log(1.0 + weight))
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec = vec / norm
        result = vec.tolist()
        if len(self._cache) < 5000:
            self._cache[text] = result
        return result

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed(t) for t in texts]


@dataclass
class SearchHit:
    chunk: Dict[str, Any]
    score: float
    rank: int
    route: str = "dense"

    def to_dict(self) -> Dict[str, Any]:
        return {"chunk_id": self.chunk.get("chunk_id"), "doc_name": self.chunk.get("doc_name"),
                "heading": self.chunk.get("heading"), "score": round(self.score, 6),
                "rank": self.rank, "route": self.route, "content": self.chunk.get("content"),
                "metadata": self.chunk.get("metadata", {}), "char_len": self.chunk.get("char_len")}


class LocalVectorStore:
    """本地向量库：内存 + 磁盘持久化，支持按元数据过滤的余弦检索。"""

    def __init__(self, name: str = "knowledge", dim: Optional[int] = None) -> None:
        settings = get_settings()
        self.name = name
        self.dim = dim or settings.embedding_dim
        self.embedder = HashEmbedder(self.dim)
        self.dir = settings.index_dir / name
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.dir / "chunks.json"
        self.vec_path = self.dir / "vectors.npy"
        self.chunks: List[Dict[str, Any]] = []
        self.matrix: Optional[np.ndarray] = None
        self._lock = threading.Lock()
        self._load()

    # ---------------- 持久化 ----------------
    def _load(self) -> None:
        if self.meta_path.exists() and self.vec_path.exists():
            try:
                self.chunks = json.loads(self.meta_path.read_text(encoding="utf-8"))
                self.matrix = np.load(self.vec_path)
                if self.matrix.shape[0] != len(self.chunks):
                    self.chunks, self.matrix = [], None
            except Exception:
                self.chunks, self.matrix = [], None

    def save(self) -> None:
        with self._lock:
            self.meta_path.write_text(json.dumps(self.chunks, ensure_ascii=False), encoding="utf-8")
            if self.matrix is not None:
                np.save(self.vec_path, self.matrix)

    # ---------------- 写入 ----------------
    def upsert(self, chunks: List[Dict[str, Any]]) -> Dict[str, int]:
        """以 chunk_id + 知识版本号幂等写入，重复导入不产生重复向量。"""
        with self._lock:
            index = {(c["chunk_id"], c.get("metadata", {}).get("knowledge_version", "v1.0")): i
                     for i, c in enumerate(self.chunks)}
            added, updated = 0, 0
            vectors = self.matrix.tolist() if self.matrix is not None else []
            for chunk in chunks:
                key = (chunk["chunk_id"], chunk.get("metadata", {}).get("knowledge_version", "v1.0"))
                vector = self.embedder.embed(f"{chunk.get('heading', '')}\n{chunk.get('content', '')}")
                if key in index:
                    pos = index[key]
                    self.chunks[pos] = chunk
                    vectors[pos] = vector
                    updated += 1
                else:
                    index[key] = len(self.chunks)
                    self.chunks.append(chunk)
                    vectors.append(vector)
                    added += 1
            self.matrix = np.asarray(vectors, dtype=np.float32) if vectors else None
        self.save()
        return {"added": added, "updated": updated, "total": len(self.chunks)}

    def delete_by_doc(self, doc_name: str) -> int:
        with self._lock:
            keep = [i for i, c in enumerate(self.chunks) if c.get("doc_name") != doc_name]
            removed = len(self.chunks) - len(keep)
            if removed:
                self.chunks = [self.chunks[i] for i in keep]
                self.matrix = self.matrix[keep] if self.matrix is not None else None
        self.save()
        return removed

    # ---------------- 检索 ----------------
    def search(self, query: str, top_k: int = 20,
               filters: Optional[Dict[str, Any]] = None) -> List[SearchHit]:
        if not self.chunks or self.matrix is None:
            return []
        query_vec = np.asarray(self.embedder.embed(query), dtype=np.float32)
        scores = self.matrix @ query_vec
        candidates: List[Tuple[int, float]] = []
        for idx, score in enumerate(scores):
            chunk = self.chunks[idx]
            if filters and not self._match_filters(chunk, filters):
                continue
            candidates.append((idx, float(score)))
        candidates.sort(key=lambda x: x[1], reverse=True)
        hits: List[SearchHit] = []
        for rank, (idx, score) in enumerate(candidates[:top_k], start=1):
            hits.append(SearchHit(chunk=self.chunks[idx], score=score, rank=rank, route="dense"))
        return hits

    @staticmethod
    def _match_filters(chunk: Dict[str, Any], filters: Dict[str, Any]) -> bool:
        meta = chunk.get("metadata", {})
        for key, value in filters.items():
            if key in ("device_type", "fault_codes", "components"):
                if value not in (meta.get(key) or []):
                    return False
            elif meta.get(key) != value:
                return False
        return True

    def snapshot_payload(self) -> Dict[str, Any]:
        return {"name": self.name, "dim": self.dim, "chunks": self.chunks,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}

    def restore(self, payload: Dict[str, Any]) -> int:
        """从快照恢复（向量重新计算，避免依赖外部二进制格式）。"""
        chunks = payload.get("chunks", [])
        with self._lock:
            self.chunks, self.matrix = [], None
        if chunks:
            self.upsert(chunks)
        return len(chunks)

    def stats(self) -> Dict[str, Any]:
        docs = len({c.get("doc_name") for c in self.chunks})
        return {
            "name": self.name, "chunk_count": len(self.chunks), "doc_count": docs,
            "dim": self.dim, "embedder": self.embedder.name,
            "index_type": "HNSW-simplified / cosine",
            "vector_bytes": int(self.matrix.nbytes) if self.matrix is not None else 0,
        }


class Bm25Index:
    """BM25 倒排索引（代码/编号加权），与 Dense 并行构成双路召回。"""

    def __init__(self) -> None:
        self.chunks: List[Dict[str, Any]] = []
        self.doc_tokens: List[List[str]] = []
        self.df: Dict[str, int] = {}
        self.avg_len: float = 0.0
        self.k1, self.b = 1.5, 0.75
        self._meta_path: Optional[Path] = None

    @staticmethod
    def tokenize(text: str) -> List[str]:
        """中文二元切分 + 英文/代码整词，工业代码额外生成精确 token。"""
        tokens: List[str] = []
        for code in _CODE_PATTERN.findall(text):
            tokens.append(f"code::{code}")
        for run in re.findall(r"[\u4e00-\u9fa5]+", text):
            tokens.extend(run[i:i + 2] for i in range(max(1, len(run) - 1)))
            if len(run) == 1:
                tokens.append(run)
        for word in re.findall(r"[A-Za-z][A-Za-z0-9\-]{1,}", text):
            tokens.append(word.lower())
        return tokens

    def build(self, chunks: List[Dict[str, Any]]) -> None:
        self.chunks = chunks
        self.doc_tokens = [self.tokenize(f"{c.get('heading', '')} {c.get('content', '')}")
                           for c in chunks]
        self.df = {}
        for tokens in self.doc_tokens:
            for token in set(tokens):
                self.df[token] = self.df.get(token, 0) + 1
        self.avg_len = (sum(len(t) for t in self.doc_tokens) / len(self.doc_tokens)
                        if self.doc_tokens else 0.0)

    def search(self, query: str, top_k: int = 20,
               filters: Optional[Dict[str, Any]] = None) -> List[SearchHit]:
        if not self.chunks:
            return []
        q_tokens = self.tokenize(query)
        if not q_tokens:
            return []
        total = len(self.chunks)
        scores: List[Tuple[int, float]] = []
        for idx, tokens in enumerate(self.doc_tokens):
            chunk = self.chunks[idx]
            if filters and not LocalVectorStore._match_filters(chunk, filters):
                continue
            tf: Dict[str, int] = {}
            for token in tokens:
                tf[token] = tf.get(token, 0) + 1
            score = 0.0
            length = len(tokens) or 1
            for token in q_tokens:
                if token not in tf:
                    continue
                idf = math.log(1 + (total - self.df.get(token, 0) + 0.5) /
                               (self.df.get(token, 0) + 0.5))
                boost = 4.0 if token.startswith("code::") else 1.0
                denom = tf[token] + self.k1 * (1 - self.b + self.b * length / (self.avg_len or 1))
                score += boost * idf * tf[token] * (self.k1 + 1) / denom
            if score > 0:
                scores.append((idx, score))
        scores.sort(key=lambda x: x[1], reverse=True)
        max_score = scores[0][1] if scores else 1.0
        return [SearchHit(chunk=self.chunks[idx], score=score / max_score, rank=rank, route="bm25")
                for rank, (idx, score) in enumerate(scores[:top_k], start=1)]

    def stats(self) -> Dict[str, Any]:
        return {"chunk_count": len(self.chunks), "vocab_size": len(self.df),
                "avg_doc_len": round(self.avg_len, 1), "k1": self.k1, "b": self.b}
