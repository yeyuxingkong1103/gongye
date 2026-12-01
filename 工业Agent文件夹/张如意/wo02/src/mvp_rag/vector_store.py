"""工单02 向量库：Milvus Lite 持久化实现（HNSW + COSINE）。

- 真实的向量数据库：milvus-lite（Milvus 官方嵌入式版本），数据落盘到 data/vectordb/。
- 索引：HNSW（M=16, efConstruction=200），距离度量 COSINE。
- 与内存版接口一致：build(chunks, vectors) / search(query_vector, top_k)。
- 本机无独立 Milvus 集群；Milvus Lite 为官方单机嵌入式部署，非“内存扫描”退化实现。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from pymilvus import MilvusClient

WO = Path(__file__).resolve().parents[2]
DELIVERY = WO.parent
# Milvus Lite 在 Windows 中文路径下无法持久化/重载 HNSW 索引（faiss 索引文件写入失败），
# 因此向量库落盘到 ASCII 路径；可用 WO02_VECTOR_DB_PATH 覆盖。
DB_DIR = DELIVERY / "data" / "vectordb"
DB_PATH = Path(os.environ.get("WO02_VECTOR_DB_PATH")
               or (Path.home() / ".wo02_vectordb" / "wo02_milvus.db"))
META_PATH = DB_DIR / "wo02_milvus_meta.json"
COLLECTION = "wo02_chunks"


class MilvusLiteStore:
    def __init__(self, db_path: Path | str = DB_PATH, collection: str = COLLECTION):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.collection = collection
        self.client = MilvusClient(str(self.db_path))
        # 重新打开持久化库时集合可能处于 released；搜索前必须 load
        if self.client.has_collection(self.collection):
            try:
                self.client.load_collection(self.collection)
            except Exception:  # noqa: BLE001
                pass

    # ---------------------------------------------------------------- build
    def build(self, chunks: list, vectors: list[list[float]], *,
              embedding_model: str, extra_meta: dict | None = None) -> dict:
        if not chunks or not vectors:
            raise ValueError("chunks/vectors 不能为空")
        dim = len(vectors[0])
        if any(len(v) != dim for v in vectors):
            raise ValueError("向量维度不一致")
        if self.client.has_collection(self.collection):
            self.client.drop_collection(self.collection)
        self.client.create_collection(self.collection, dimension=dim,
                                      metric_type="COSINE")
        rows = []
        for i, (c, v) in enumerate(zip(chunks, vectors)):
            rows.append({
                "id": i,
                "vector": [float(x) for x in v],
                "chunk_id": c.chunk_id,
                "doc": c.doc,
                "section": c.section or "",
                "text": c.text,
                "chars": int(c.chars),
                "strategy": c.meta.get("strategy", "fixed"),
                "memory_type": "long_term",
                "entity_id": c.doc,
            })
        # 分批插入，避免单次请求过大
        for start in range(0, len(rows), 200):
            self.client.insert(self.collection, rows[start:start + 200])
        # HNSW：先释放并删除默认索引，再创建 HNSW，最后加载
        self.client.release_collection(self.collection)
        try:
            self.client.drop_index(self.collection, index_name="vector")
        except Exception:  # noqa: BLE001 - 默认索引可能不存在
            pass
        idx = self.client.prepare_index_params()
        idx.add_index(field_name="vector", index_type="HNSW", metric_type="COSINE",
                      params={"M": 16, "efConstruction": 200})
        self.client.create_index(self.collection, index_params=idx)
        self.client.load_collection(self.collection)
        meta = {
            "backend": "milvus-lite",
            "db_path": str(self.db_path),
            "collection": self.collection,
            "embedding_model": embedding_model,
            "dim": dim,
            "chunks": len(rows),
            "metric_type": "COSINE",
            "index_type": "HNSW",
            "hnsw_params": {"M": 16, "efConstruction": 200},
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            **(extra_meta or {}),
        }
        META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        self.meta = meta
        return meta

    # ---------------------------------------------------------------- search
    def search(self, query_vector: list[float], top_k: int = 3) -> list[dict]:
        try:
            self.client.load_collection(self.collection)
        except Exception:  # noqa: BLE001 - 已加载时忽略
            pass
        res = self.client.search(self.collection, data=[query_vector], limit=top_k,
                                 output_fields=["chunk_id", "doc", "section", "text",
                                                "chars", "strategy", "memory_type"])
        rows = res[0] if res else []
        out = []
        for r in rows:
            ent = r.get("entity", {})
            out.append({
                "chunk_id": ent.get("chunk_id"),
                "source": ent.get("doc"),
                "section": ent.get("section", ""),
                "text": ent.get("text", ""),
                "chars": ent.get("chars"),
                "strategy": ent.get("strategy", "fixed"),
                "memory_type": ent.get("memory_type", "long_term"),
                "score": round(float(r.get("distance", 0.0)), 6),
            })
        return out

    def stats(self) -> dict:
        meta = {}
        if META_PATH.exists():
            try:
                meta = json.loads(META_PATH.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        return {"backend": "milvus-lite", "db_path": str(self.db_path),
                "collection": self.collection, **meta}

    def has_data(self) -> bool:
        try:
            return (self.client.has_collection(self.collection)
                    and self.client.get_collection_stats(self.collection).get("row_count", 0) > 0)
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:  # noqa: BLE001
            pass
