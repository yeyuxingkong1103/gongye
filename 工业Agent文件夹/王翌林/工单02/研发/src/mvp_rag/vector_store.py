# -*- coding: utf-8 -*-
"""Qdrant 单节点向量库封装（HNSW + 余弦相似度）。

基线要求：单节点 Qdrant，索引 HNSW，距离 Cosine，纯稠密检索 Top-K。
考虑到本机为单机教学环境，使用 qdrant-client 的本地内存实例，并把向量与
payload 持久化为 .npz 文件，进程重启时秒级重建，避免重复调用嵌入模型。
"""
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .config import Config

try:
    from qdrant_client import QdrantClient, models
except Exception as exc:  # pragma: no cover
    raise ImportError("需要安装 qdrant-client：pip install qdrant-client") from exc


@dataclass
class SearchHit:
    """一条检索命中结果。"""

    chunk_id: str
    doc_id: str
    section: str
    text: str
    score: float
    length: int

    def to_dict(self) -> Dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "section": self.section,
            "text": self.text,
            "score": round(float(self.score), 4),
            "length": self.length,
        }


class QdrantStore:
    """Qdrant 向量库：建库、写入、持久化、Top-K 检索。"""

    def __init__(
        self,
        collection: str = Config.COLLECTION,
        dim: int = Config.EMBED_DIM,
        distance: str = Config.DISTANCE,
        hnsw_m: int = Config.HNSW_M,
        hnsw_ef_construct: int = Config.HNSW_EF_CONSTRUCT,
    ) -> None:
        self.collection = collection
        self.dim = dim
        self.distance = distance.upper()
        self.hnsw_m = hnsw_m
        self.hnsw_ef_construct = hnsw_ef_construct
        self.client = QdrantClient(":memory:")  # 单节点本地实例
        self._lock = threading.Lock()
        self._created = False

    # ---------------- 建库 ----------------
    def ensure_collection(self, recreate: bool = False) -> None:
        with self._lock:
            exists = False
            try:
                self.client.get_collection(self.collection)
                exists = True
            except Exception:
                exists = False
            if recreate and exists:
                self.client.delete_collection(self.collection)
                exists = False
            if not exists:
                self.client.create_collection(
                    collection_name=self.collection,
                    vectors_config=models.VectorParams(
                        size=self.dim,
                        distance=models.Distance.COSINE,
                        hnsw_config=models.HnswConfigDiff(
                            m=self.hnsw_m, ef_construct=self.hnsw_ef_construct
                        ),
                    ),
                )
            self._created = True

    # ---------------- 写入 ----------------
    def upsert(self, ids: List[int], vectors: np.ndarray, payloads: List[Dict]) -> None:
        if not self._created:
            self.ensure_collection()
        points = [
            models.PointStruct(id=int(pid), vector=np.asarray(vec, dtype=float).tolist(), payload=payload)
            for pid, vec, payload in zip(ids, vectors, payloads)
        ]
        with self._lock:
            self.client.upsert(collection_name=self.collection, points=points, wait=True)

    # ---------------- 检索 ----------------
    def search(self, query_vector: np.ndarray, top_k: int = Config.TOP_K) -> List[SearchHit]:
        qv = np.asarray(query_vector, dtype=float).tolist()
        with self._lock:
            if hasattr(self.client, "query_points"):
                # qdrant-client >= 1.10 推荐 API
                resp = self.client.query_points(
                    collection_name=self.collection, query=qv, limit=int(top_k), with_payload=True
                )
                points = resp.points
            else:  # 兼容旧版
                points = self.client.search(
                    collection_name=self.collection, query_vector=qv, limit=int(top_k), with_payload=True
                )
        hits: List[SearchHit] = []
        for p in points:
            payload = p.payload or {}
            text = payload.get("text", "")
            hits.append(
                SearchHit(
                    chunk_id=payload.get("chunk_id", str(p.id)),
                    doc_id=payload.get("doc_id", ""),
                    section=payload.get("section", ""),
                    text=text,
                    score=float(p.score),
                    length=int(payload.get("length", len(text))),
                )
            )
        return hits

    # ---------------- 持久化 ----------------
    def save(self, npz_path: Path, meta_path: Path, meta: Optional[Dict] = None) -> None:
        """把全部向量与 payload 存成 npz + meta.json。"""
        npz_path = Path(npz_path)
        meta_path = Path(meta_path)
        # 通过 scroll 全量取回（教学数据规模小，可接受）
        records = self.client.scroll(
            collection_name=self.collection, limit=100000, with_payload=True, with_vectors=True
        )[0]
        ids = np.array([int(r.id) for r in records], dtype=np.int64)

        def _vec(r):
            v = r.vector
            if isinstance(v, dict):  # 命名向量
                v = list(v.values())[0]
            return np.asarray(v, dtype=np.float32)

        vectors = np.array([_vec(r) for r in records], dtype=np.float32) if records else np.zeros((0, self.dim), np.float32)
        payloads = [r.payload or {} for r in records]
        npz_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(npz_path, ids=ids, vectors=vectors, payloads=np.array(json.dumps(payloads, ensure_ascii=False)))
        if meta is not None:
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def load(self, npz_path: Path) -> int:
        """从 npz 恢复向量库。"""
        data = np.load(Path(npz_path), allow_pickle=False)
        ids = data["ids"].tolist()
        vectors = data["vectors"]
        payloads = json.loads(str(data["payloads"].item()))
        self.ensure_collection(recreate=True)
        if ids:
            self.upsert(ids, vectors, payloads)
        return len(ids)

    def count(self) -> int:
        try:
            info = self.client.get_collection(self.collection)
            return int(info.points_count or 0)
        except Exception:
            return 0
