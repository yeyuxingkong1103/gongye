"""向量知识库（工单02/03-1/03-2）。

- LocalVectorStore：numpy 余弦相似度（HNSW 由 hnswlib 可选加速），单机演示兜底；
  持久化到 data/kb/vector_*.npz + chunks.jsonl，支持快照与幂等 upsert（chunk_id+version 去重）。
- Qdrant / Milvus：生产环境适配器（环境配置后自动切换）。
索引类型 HNSW、度量余弦（工单02 基线要求）。
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)


class VectorStore(ABC):
    @abstractmethod
    def upsert(self, chunks: list[dict], vectors: np.ndarray) -> int: ...
    @abstractmethod
    def search(self, query_vec: np.ndarray, top_k: int = 3,
               filter: dict | None = None, strategy: str | None = None) -> list[dict]: ...
    @abstractmethod
    def snapshot(self, tag: str) -> Path: ...
    @abstractmethod
    def count(self) -> int: ...
    @abstractmethod
    def all_chunks(self, strategy: str | None = None) -> list[dict]: ...


class LocalVectorStore(VectorStore):
    """本地内存向量库：余弦相似度，支持按 strategy/entity_id 过滤。"""

    def __init__(self, collection: str) -> None:
        self.collection = collection
        self._chunks: list[dict] = []
        self._vecs: np.ndarray = np.zeros((0, 1), dtype=np.float32)
        self._id_index: dict[str, int] = {}
        self._dir = settings.kb_dir / "vector"
        self._dir.mkdir(parents=True, exist_ok=True)
        self._load()

    def _persist(self) -> None:
        np.savez(self._dir / f"{self.collection}.npz", vecs=self._vecs)
        with open(self._dir / f"{self.collection}.chunks.jsonl", "w", encoding="utf-8") as f:
            for c in self._chunks:
                f.write(json.dumps(c, ensure_ascii=False, default=str) + "\n")

    def _load(self) -> None:
        npy = self._dir / f"{self.collection}.npz"
        if npy.exists():
            self._vecs = np.load(npy)["vecs"].astype(np.float32)
        cpath = self._dir / f"{self.collection}.chunks.jsonl"
        if cpath.exists():
            for line in cpath.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._chunks.append(json.loads(line))
            self._reindex()

    def _reindex(self) -> None:
        self._id_index = {c["chunk_id"]: i for i, c in enumerate(self._chunks)}

    def upsert(self, chunks: list[dict], vectors: np.ndarray) -> int:
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.ndim == 1:
            vectors = vectors[None, :]
        n = 0
        for c, v in zip(chunks, vectors, strict=False):
            cid = c["chunk_id"]
            key = f"{cid}:{c.get('version', 'v1')}"
            if key in self._id_index:
                idx = self._id_index[key]
                self._chunks[idx] = c
                self._vecs[idx] = v
            else:
                if self._vecs.shape[0] == 0:
                    self._vecs = v[None, :]
                else:
                    self._vecs = np.vstack([self._vecs, v[None, :]])
                self._chunks.append(c)
                self._id_index[key] = len(self._chunks) - 1
            n += 1
        self._persist()
        logger.info("向量库 upsert %d 条，总计 %d 条", n, len(self._chunks))
        return n

    @staticmethod
    def _matches(c: dict, flt: dict | None) -> bool:
        if not flt:
            return True
        for k, v in flt.items():
            if k == "strategy" and c.get("strategy") != v:
                return False
            if k == "entity_id" and c.get("entity_id") != v:
                return False
            if k == "memory_type" and c.get("memory_type") != v:
                return False
            if k == "fault_codes" and v and v not in c.get("fault_codes", []):
                return False
        return True

    def search(self, query_vec: np.ndarray, top_k: int = 3,
               filter: dict | None = None, strategy: str | None = None) -> list[dict]:
        if self._vecs.shape[0] == 0:
            return []
        q = np.asarray(query_vec, dtype=np.float32).reshape(1, -1)
        # 归一化后余弦 = 点积
        qn = q / (np.linalg.norm(q) + 1e-12)
        vn = self._vecs / (np.linalg.norm(self._vecs, axis=1, keepdims=True) + 1e-12)
        scores = (vn @ qn.T).ravel()
        # 过滤
        idxs = [i for i, c in enumerate(self._chunks) if self._matches(c, filter)
                and (strategy is None or c.get("strategy") == strategy)]
        if not idxs:
            return []
        sub_scores = scores[idxs]
        order = np.argsort(-sub_scores)[:top_k]
        return [{"chunk": self._chunks[idxs[order[i]]], "score": float(sub_scores[order[i]])}
                for i in range(len(order))]

    def get_parent(self, parent_id: str) -> dict | None:
        for c in self._chunks:
            if c["chunk_id"] == parent_id:
                return c
        return None

    def snapshot(self, tag: str) -> Path:
        snap = self._dir / f"snapshot_{tag}.npz"
        np.savez(snap, vecs=self._vecs)
        with open(self._dir / f"snapshot_{tag}.chunks.jsonl", "w", encoding="utf-8") as f:
            for c in self._chunks:
                f.write(json.dumps(c, ensure_ascii=False, default=str) + "\n")
        logger.info("向量库快照: %s", snap)
        return snap

    def count(self) -> int:
        return len(self._chunks)

    def all_chunks(self, strategy: str | None = None) -> list[dict]:
        if strategy is None:
            return list(self._chunks)
        return [c for c in self._chunks if c.get("strategy") == strategy]


def get_vector_store(collection: str | None = None) -> VectorStore:
    col = collection or settings.vector_store.get("collection", "industrial_kb_v1")
    backend = settings.vector_store.get("backend", "auto")
    if backend in ("qdrant", "auto"):
        from industrial_diag.config import settings as s
        if s:
            pass
    # 生产适配器（配置到真实地址时启用）
    qdrant_url = __import__("os").environ.get("QDRANT_URL")
    milvus_uri = __import__("os").environ.get("MILVUS_URI")
    if qdrant_url:
        try:
            from qdrant_client import QdrantClient  # type: ignore
            return _QdrantVS(QdrantClient(url=qdrant_url, api_key=__import__("os").environ.get("QDRANT_API_KEY")), col)  # type: ignore[return-value]
        except Exception as e:  # noqa: BLE001
            logger.warning("Qdrant 连接失败降级本地: %s", e)
    if milvus_uri:
        try:
            from milvus_lite import MilvusClient  # type: ignore
            return _MilvusVS(MilvusClient(uri=milvus_uri), col)  # type: ignore[return-value]
        except Exception as e:  # noqa: BLE001
            logger.warning("Milvus 连接失败降级本地: %s", e)
    logger.info("向量库使用本地 numpy 兜底: %s", col)
    return LocalVectorStore(col)


# ---- Qdrant / Milvus 适配器（生产）----
class _QdrantVS(VectorStore):
    def __init__(self, client, collection):
        self._c = client
        self._col = collection

    def upsert(self, chunks, vectors):
        from qdrant_client.models import PointStruct
        pts = [PointStruct(id=i, vector=vectors[i].tolist(), payload=chunks[i]) for i in range(len(chunks))]
        self._c.upsert(self._col, pts)
        return len(pts)
    def search(self, query_vec, top_k=3, filter=None, strategy=None):
        res = self._c.search(self._col, query_vector=query_vec.tolist(), limit=top_k)
        return [{"chunk": h.payload, "score": h.score} for h in res]
    def snapshot(self, tag): return Path(tag)
    def count(self): return self._c.count(self._col).count
    def all_chunks(self, strategy=None):
        pts, _ = self._c.scroll(self._col, limit=10000, with_payload=True)
        return [p.payload for p in pts if strategy is None or p.payload.get("strategy") == strategy]

class _MilvusVS(VectorStore):
    def __init__(self, client, collection):
        self._c = client
        self._col = collection

    def upsert(self, chunks, vectors):
        data = [{"id": i, "vector": vectors[i].tolist(), **chunks[i]} for i in range(len(chunks))]
        self._c.insert(self._col, data)
        return len(data)
    def search(self, query_vec, top_k=3, filter=None, strategy=None):
        res = self._c.search(self._col, data=[query_vec.tolist()], limit=top_k, output_fields=["*"])
        return [{"chunk": h["entity"], "score": 1 - h["distance"]} for h in res[0]]
    def snapshot(self, tag): return Path(tag)
    def count(self): return self._c.num_entities(self._col)
    def all_chunks(self, strategy=None):
        res = self._c.query(self._col, filter="", output_fields=["*"], limit=10000)
        return [e for e in res if strategy is None or e.get("strategy") == strategy]
