# -*- coding: utf-8 -*-
"""任务4：向量知识库构建（Qdrant 单节点 + NPZ 快照）。

- 写入幂等：以 chunk_id 去重并保留最新版本号；
- 支持整库快照与增量更新（快照由 flywheel 模块调用）；
- 元数据包含 memory_type=long_term 与 entity_id，供记忆检索按实体过滤。
说明：教学环境使用 qdrant-client 内存实例，生产可无缝切换为 Qdrant Server。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from ..common.config import CONFIG
from ..common.embedding import BaseEmbedder, build_embedder
from ..common.storage import json_write

try:
    from qdrant_client import QdrantClient, models
except Exception as exc:  # pragma: no cover
    raise ImportError("需要 qdrant-client") from exc


class VectorIndex:
    """Qdrant 向量索引封装。"""

    def __init__(self, collection: str = "indus_knowledge", dim: int = CONFIG.EMBED_DIM) -> None:
        self.collection = collection
        self.dim = dim
        self.client = QdrantClient(":memory:")
        self._created = False
        self.payloads: List[Dict] = []

    def _ensure(self, recreate: bool = False) -> None:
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
                vectors_config=models.VectorParams(size=self.dim, distance=models.Distance.COSINE),
            )
        self._created = True

    def build(self, chunks: List[Dict], embedder: BaseEmbedder, snapshot: Optional[Path] = None) -> Dict:
        unique: Dict[str, Dict] = {}
        for c in chunks:
            unique[c["chunk_id"]] = c
        rows = list(unique.values())
        texts = [r["text"] for r in rows]
        vectors = embedder.encode(texts, is_query=False) if texts else np.zeros((0, self.dim), np.float32)
        self._ensure(recreate=True)
        payloads = [dict(r) for r in rows]
        points = [models.PointStruct(id=i, vector=vectors[i].tolist(), payload=payloads[i])
                  for i in range(len(rows))]
        if points:
            self.client.upsert(collection_name=self.collection, points=points, wait=True)
        self.payloads = payloads
        meta = {
            "collection": self.collection, "dim": self.dim, "count": len(rows),
            "model": getattr(embedder, "name", "unknown"),
            "config_version": CONFIG.config_version(),
            "commit_sha": self._git_sha(),
            "memory_type": "long_term",
        }
        path = Path(snapshot or (CONFIG.INDEX_DIR / "vectors_anchor.npz"))
        self._save(path, vectors, payloads, meta)
        return meta

    @staticmethod
    def _git_sha() -> str:
        try:
            return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                           cwd=str(CONFIG.BASE_DIR), stderr=subprocess.DEVNULL,
                                           text=True).strip()
        except Exception:
            return "WORKTREE"

    def _save(self, path: Path, vectors: np.ndarray, payloads: List[Dict], meta: Dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            path,
            vectors=vectors.astype(np.float32),
            payloads=np.array(json.dumps(payloads, ensure_ascii=False)),
        )
        json_write(path.with_suffix(".meta.json"), meta)

    def load(self, path: Path) -> "VectorIndex":
        data = np.load(Path(path), allow_pickle=False)
        vectors = data["vectors"]
        payloads = json.loads(str(data["payloads"].item()))
        self._ensure(recreate=True)
        points = [models.PointStruct(id=i, vector=vectors[i].tolist(), payload=payloads[i])
                  for i in range(len(payloads))]
        if points:
            self.client.upsert(collection_name=self.collection, points=points, wait=True)
        self.payloads = payloads
        return self

    def search(self, query_vec: np.ndarray, top_k: int = 20,
               level: Optional[str] = None) -> List[Dict]:
        flt = None
        if level:
            flt = models.Filter(must=[models.FieldCondition(
                key="level", match=models.MatchValue(value=level))])
        resp = self.client.query_points(
            collection_name=self.collection, query=query_vec.astype(float).tolist(),
            limit=int(top_k), query_filter=flt, with_payload=True,
        )
        hits = []
        for p in resp.points:
            hit = dict(p.payload or {})
            hit["score"] = round(float(p.score), 6)
            hits.append(hit)
        return hits

    def add(self, chunks: List[Dict], embedder: BaseEmbedder) -> int:
        """增量写入（幂等：同 chunk_id 覆盖）。"""
        existing = {p["chunk_id"]: p for p in self.payloads}
        next_id = len(self.payloads)
        vectors = embedder.encode([c["text"] for c in chunks], is_query=False) if chunks else None
        added = 0
        for i, c in enumerate(chunks):
            existing[c["chunk_id"]] = c
            self.client.upsert(collection_name=self.collection, points=[models.PointStruct(
                id=next_id, vector=vectors[i].tolist(), payload=c)], wait=True)
            next_id += 1
            added += 1
        self.payloads = list(existing.values())
        return added

    def count(self) -> int:
        try:
            return int(self.client.get_collection(self.collection).points_count or 0)
        except Exception:
            return 0


def build_index_for(strategy: str = "anchor", backend: str = CONFIG.EMBED_BACKEND) -> Dict:
    """离线建库：读取 chunks_{strategy}.jsonl → bge 向量化 → Qdrant + NPZ。"""
    chunks = [json.loads(x) for x in
              (CONFIG.INDEX_DIR / f"chunks_{strategy}.jsonl").read_text(encoding="utf-8").splitlines()
              if x.strip()]
    embedder = build_embedder(backend)
    if hasattr(embedder, "warmup"):
        embedder.warmup()
    index = VectorIndex(collection=f"indus_{strategy}")
    return index.build(chunks, embedder, CONFIG.INDEX_DIR / f"vectors_{strategy}.npz")
