# -*- coding: utf-8 -*-
"""
向量库（HNSW + 余弦相似度）
=========================
工单02 要求：单节点 Milvus / Qdrant 构建标量集合，索引 HNSW，度量余弦，检索 Top-3。

实现策略（同一接口两种后端）：
    - faiss：`IndexHNSWFlat(dim, M, METRIC_INNER_PRODUCT)`，向量先 L2 归一化，
      内积即余弦，纯本地、零依赖服务；
    - milvus-lite：若安装了 pymilvus + milvus_lite，可切换为 Milvus 本地文件库。

对外只暴露 `HnswVectorStore`：build / search / save / load。
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

import numpy as np

from .chunker import Chunk
from .config import SETTINGS


@dataclass
class SearchHit:
    """一条检索结果：切片 + 余弦相似度分数。"""
    chunk: Chunk
    score: float

    def to_dict(self) -> dict:
        d = self.chunk.to_dict()
        d["score"] = round(float(self.score), 4)
        return d


class HnswVectorStore:
    """HNSW 向量索引封装（默认 faiss 后端）。"""

    def __init__(self, dim: int = None, m: int = None, ef_search: int = None,
                 backend: str = "faiss"):
        self.dim = dim or SETTINGS.embedding_dim
        self.m = m or SETTINGS.hnsw_m
        self.ef_search = ef_search or SETTINGS.hnsw_ef_search
        self.backend = backend
        self.index = None
        self.chunks: List[Chunk] = []
        self._milvus = None

    # ------------------------------------------------------------------ 构建
    def build(self, vectors: np.ndarray, chunks: List[Chunk]) -> None:
        """用已归一化的向量矩阵建索引，并保存切片元数据。"""
        if len(vectors) != len(chunks):
            raise ValueError("向量数(%d)与切片数(%d)不一致" % (len(vectors), len(chunks)))
        self.chunks = list(chunks)
        if self.backend == "milvus":
            self._build_milvus(vectors)
        else:
            self._build_faiss(vectors)

    def _build_faiss(self, vectors: np.ndarray) -> None:
        import faiss

        # METRIC_INNER_PRODUCT + 归一化向量 = 余弦相似度
        index = faiss.IndexHNSWFlat(self.dim, self.m, faiss.METRIC_INNER_PRODUCT)
        index.hnsw.efSearch = self.ef_search
        index.add(np.ascontiguousarray(vectors, dtype="float32"))
        self.index = index

    def _build_milvus(self, vectors: np.ndarray) -> None:
        from pymilvus import MilvusClient

        db_path = str(SETTINGS.index_dir / "mvp_milvus.db")
        if os.path.exists(db_path):
            os.remove(db_path)  # 重建索引时先清空，保证幂等
        client = MilvusClient(db_path)
        client.create_collection(collection_name="kb_mvp", dimension=self.dim,
                                 metric_type="COSINE", index_type="HNSW",
                                 params={"M": self.m, "efConstruction": 200})
        data = [{"id": i, "vector": vectors[i].tolist()} for i in range(len(vectors))]
        client.insert(collection_name="kb_mvp", data=data)
        client.load_collection("kb_mvp")
        self._milvus = client

    # ------------------------------------------------------------------ 检索
    def search(self, query_vector: np.ndarray, k: int = None) -> List[SearchHit]:
        """返回 Top-K 命中（分数为余弦相似度，越大越相似）。"""
        k = k or SETTINGS.top_k
        q = np.asarray(query_vector, dtype="float32").reshape(1, -1)
        if self.backend == "milvus" and self._milvus is not None:
            res = self._milvus.search(collection_name="kb_mvp", data=q.tolist(),
                                      limit=k, output_fields=["id"])
            hits = []
            for item in res[0]:
                idx = int(item["id"])
                hits.append(SearchHit(chunk=self.chunks[idx], score=float(item["distance"])))
            return hits

        scores, idxs = self.index.search(np.ascontiguousarray(q), k)
        return [SearchHit(chunk=self.chunks[int(i)], score=float(s)) for s, i in zip(scores[0], idxs[0])]

    # ------------------------------------------------------------------ 持久化
    def save(self, index_dir: Path = None) -> None:
        """把索引与切片元数据落盘，避免每次启动重建。"""
        index_dir = Path(index_dir or SETTINGS.index_dir)
        index_dir.mkdir(parents=True, exist_ok=True)
        if self.backend == "faiss":
            import faiss
            # 注意：faiss.write_index 不支持中文路径，这里序列化为字节再落盘
            buf = faiss.serialize_index(self.index)
            np.save(str(index_dir / "hnsw.index.npy"), buf)
        with open(index_dir / "chunks.jsonl", "w", encoding="utf-8") as f:
            for c in self.chunks:
                f.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")
        meta = {"dim": self.dim, "m": self.m, "count": len(self.chunks),
                "backend": self.backend, "metric": "cosine", "index": "HNSW"}
        (index_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def load(self, index_dir: Path = None) -> bool:
        """尝试从磁盘恢复；任一文件缺失则返回 False 由调用方重建。"""
        index_dir = Path(index_dir or SETTINGS.index_dir)
        idx_file, chunk_file = index_dir / "hnsw.index.npy", index_dir / "chunks.jsonl"
        if self.backend == "milvus" or not (idx_file.exists() and chunk_file.exists()):
            return False
        import faiss
        # 与 save 对称：从字节反序列化，规避 faiss 对中文路径的限制
        self.index = faiss.deserialize_index(np.load(str(idx_file)))
        self.index.hnsw.efSearch = self.ef_search
        self.chunks = []
        with open(chunk_file, encoding="utf-8") as f:
            for line in f:
                d = json.loads(line)
                self.chunks.append(Chunk(
                    chunk_id=d["chunk_id"], doc_id=d["doc_id"], source=d["source"],
                    folder=d["folder"], chunk_index=d["chunk_index"], text=d["text"],
                    start=d["start"], char_len=d["char_len"]))
        return len(self.chunks) > 0

    def stats(self) -> dict:
        """索引统计（切片数、平均长度、覆盖文档数），用于白盒展示。"""
        lens = [c.char_len for c in self.chunks] or [0]
        return {
            "chunks": len(self.chunks),
            "docs": len({c.doc_id for c in self.chunks}),
            "avg_chars": round(sum(lens) / len(lens), 1),
            "backend": self.backend,
            "metric": "cosine",
            "index_type": "HNSW",
        }
