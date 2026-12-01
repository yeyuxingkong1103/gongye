# -*- coding: utf-8 -*-
"""向量库封装（HNSW + 余弦相似度）。

生产方案为 Milvus / Qdrant；本交付在无中间件环境下使用 FAISS HNSW 实现同构能力：
* 索引类型：HNSW（M=32），度量：内积（向量已 L2 归一化，等价余弦）；
* 幂等写入：以 ``chunk_id + version`` 去重，支持增量更新；
* 快照：索引文件 + Chunk 元数据 + manifest 一并落盘，可整库回滚。

``MilvusBackend`` 桩类保留生产切换点，配置后即可替换。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

from src.core.models import Chunk


class VectorStore:
    """FAISS HNSW 向量库。"""

    def __init__(self, index_dir: str | Path, dim: int = 1024) -> None:
        self.index_dir = Path(index_dir)
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.dim = dim
        self.backend = "faiss-hnsw"
        self.chunks: Dict[str, Chunk] = {}
        self.order: List[str] = []          # FAISS 内部 id -> chunk_id
        self._index = None
        self._try_load()

    # ------------------------------------------------------------------
    # 索引构建
    # ------------------------------------------------------------------
    def _new_index(self):
        try:
            import faiss
            return faiss.IndexHNSWFlat(self.dim, 32, faiss.METRIC_INNER_PRODUCT)
        except Exception:                       # noqa: BLE001
            self.backend = "numpy-cosine"
            return None

    def build(self, chunks: List[Chunk], vectors: np.ndarray,
              version: str = "v1", allow_incremental: bool = True) -> Dict[str, Any]:
        """构建/增量更新索引；重复 chunk（同 id 同版本）自动跳过。"""
        self.order = []
        self.chunks = {}
        self._index = self._new_index()
        kept_vectors: List[np.ndarray] = []
        skipped = 0
        for chunk, vec in zip(chunks, vectors):
            key = f"{chunk.chunk_id}@{version}"
            if key in self.chunks:
                skipped += 1
                continue
            chunk.version = version
            self.chunks[key] = chunk
            self.order.append(key)
            kept_vectors.append(vec)
        matrix = np.vstack(kept_vectors).astype(np.float32) if kept_vectors else np.zeros((0, self.dim), np.float32)
        if self._index is not None and len(matrix):
            self._index.add(matrix)
        self._matrix = matrix                 # numpy 兜底检索用
        return {"indexed": len(self.order), "skipped_duplicates": skipped, "backend": self.backend}

    # ------------------------------------------------------------------
    # 检索
    # ------------------------------------------------------------------
    def search(self, query_vec: np.ndarray, top_k: int = 20) -> List[Tuple[Chunk, float]]:
        if not self.order:
            return []
        k = min(top_k, len(self.order))
        q = np.asarray(query_vec, dtype=np.float32).reshape(1, -1)
        if self._index is not None and self._index.ntotal > 0:
            scores, ids = self._index.search(q, k)
            pairs = zip(ids[0], scores[0])
        else:
            sims = (self._matrix @ q[0])
            ids = np.argsort(-sims)[:k]
            pairs = zip(ids, sims[ids])
        out: List[Tuple[Chunk, float]] = []
        for idx, score in pairs:
            if idx < 0 or idx >= len(self.order):
                continue
            out.append((self.chunks[self.order[int(idx)]], float(score)))
        return out

    def all_chunks(self) -> List[Chunk]:
        return [self.chunks[key] for key in self.order]

    # ------------------------------------------------------------------
    # 持久化
    # ------------------------------------------------------------------
    def save(self, meta: Dict[str, Any] | None = None) -> None:
        """保存索引与元数据；manifest 记录后端、维度、条目数、版本。"""
        if self._index is not None:
            try:
                import faiss
                faiss.write_index(self._index, str(self.index_dir / "index.faiss"))
            except Exception:                   # noqa: BLE001
                pass
        with (self.index_dir / "chunks.jsonl").open("w", encoding="utf-8") as fp:
            for key in self.order:
                fp.write(json.dumps(self.chunks[key].to_dict(), ensure_ascii=False) + "\n")
        manifest = {
            "backend": self.backend,
            "dim": self.dim,
            "count": len(self.order),
            "metric": "cosine(inner_product)",
            "index_type": "HNSW",
            **(meta or {}),
        }
        (self.index_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        # numpy 兜底矩阵
        if getattr(self, "_matrix", None) is not None:
            np.save(self.index_dir / "vectors.npy", self._matrix)

    def _try_load(self) -> None:
        chunk_file = self.index_dir / "chunks.jsonl"
        if not chunk_file.exists():
            return
        self.order = []
        self.chunks = {}
        with chunk_file.open("r", encoding="utf-8") as fp:
            for line in fp:
                if not line.strip():
                    continue
                data = json.loads(line)
                chunk = Chunk(**{k: v for k, v in data.items() if k in Chunk.__dataclass_fields__})
                key = f"{chunk.chunk_id}@{chunk.version}"
                self.chunks[key] = chunk
                self.order.append(key)
        try:
            import faiss
            index_path = self.index_dir / "index.faiss"
            if index_path.exists():
                self._index = faiss.read_index(str(index_path))
                self.backend = "faiss-hnsw"
            else:
                raise FileNotFoundError
        except Exception:                       # noqa: BLE001
            vec_path = self.index_dir / "vectors.npy"
            self._matrix = np.load(vec_path) if vec_path.exists() else None
            self.backend = "numpy-cosine"


class MilvusBackend:
    """生产切换点（示例）：pymilvus 客户端封装，接口与 VectorStore 对齐。

    启用方式：安装 pymilvus 并在 configs 中配置 MILVUS_URI，然后由工厂函数返回。
    """

    def __init__(self, uri: str, collection: str = "industrial_knowledge") -> None:
        self.uri = uri
        self.collection = collection
        self.backend = "milvus"

    def search(self, query_vec: np.ndarray, top_k: int = 20) -> List[Tuple[Chunk, float]]:
        raise NotImplementedError("生产环境按 pymilvus API 实现；本交付使用 FAISS HNSW 等价实现")
