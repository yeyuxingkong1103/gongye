# -*- coding: utf-8 -*-
"""向量库：本地 NumPy 实现 + Milvus 适配器。

本地实现负责“可运行、可复现”：一次构建把 Chunk、向量矩阵和版本清单落盘；
Milvus 适配器负责生产部署，二者接口一致（build / search / snapshot）。
"""
import json
import time
from pathlib import Path
from typing import Dict, List

import numpy as np

from . import config
from .models import Chunk


class LocalVectorStore:
    """轻量向量库：余弦相似度 + 元数据过滤 + 幂等写入。"""

    def __init__(self, embedder) -> None:
        self.embedder = embedder
        self.chunks: List[Chunk] = []
        self.matrix = np.zeros((0, int(getattr(embedder, "dim", 1024))), dtype=np.float32)
        self._seen = set()

    def build(self, chunks: List[Chunk], version: str = config.CHUNK_VERSION) -> int:
        """批量写入；以 Chunk ID + 版本号去重，保证幂等。"""
        new_chunks = []
        for chunk in chunks:
            key = (chunk.chunk_id, version)
            if key in self._seen:
                continue
            self._seen.add(key)
            new_chunks.append(chunk)
        if not new_chunks:
            return 0
        if hasattr(self.embedder, "fit"):
            self.embedder.fit([c.text for c in self.chunks + new_chunks])
            self.matrix = np.asarray(self.embedder.encode([c.text for c in self.chunks]),
                                     dtype=np.float32) if self.chunks else self.matrix
        vectors = self.embedder.encode([c.text for c in new_chunks])
        self.chunks.extend(new_chunks)
        self.matrix = np.vstack([self.matrix, np.asarray(vectors, dtype=np.float32)])
        return len(new_chunks)

    def search(self, query: str, topk: int = 20, entity_id: str = "") -> List[Dict]:
        """按余弦相似度召回 Top-K，可按实体 ID 过滤（记忆检索用）。"""
        if not self.chunks:
            return []
        q = np.asarray(self.embedder.encode_one(query), dtype=np.float32)
        scores = self.matrix @ q
        order = np.argsort(-scores)
        results = []
        for idx in order:
            chunk = self.chunks[int(idx)]
            if entity_id and entity_id not in (chunk.entity_id + chunk.text):
                continue
            results.append({"chunk": chunk, "score": round(float(scores[int(idx)]), 6),
                            "rank": len(results) + 1})
            if len(results) >= topk:
                break
        return results

    def snapshot(self, out_dir: Path, version: str = config.CHUNK_VERSION) -> Dict:
        """整库快照：Chunk 元数据 + 向量矩阵 + 版本清单，支持回滚比对。"""
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / "chunks.jsonl", "w", encoding="utf-8") as f:
            for chunk in self.chunks:
                f.write(json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n")
        np.save(out_dir / "embeddings.npy", self.matrix)
        manifest = {
            "version": version, "chunk_count": len(self.chunks),
            "dim": int(self.matrix.shape[1]) if self.matrix.size else 0,
            "embedding": getattr(self.embedder, "model_name", "hash"),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest

    @classmethod
    def load(cls, in_dir: Path, embedder) -> "LocalVectorStore":
        """从快照恢复向量库。"""
        store = cls(embedder)
        in_dir = Path(in_dir)
        store.matrix = np.load(in_dir / "embeddings.npy")
        with open(in_dir / "chunks.jsonl", "r", encoding="utf-8") as f:
            store.chunks = [Chunk(**json.loads(line)) for line in f if line.strip()]
        return store


class MilvusVectorStore:
    """Milvus 适配器（生产模式）。

    需要安装 pymilvus 并配置 `KB_MILVUS_URI`；本演示环境未启动 Milvus，
    因此保持惰性导入，不影响本地模式。
    """

    def __init__(self, embedder) -> None:
        from pymilvus import MilvusClient  # type: ignore
        self.client = MilvusClient(uri=config.MILVUS_URI) if hasattr(config, "MILVUS_URI") else None
        self.embedder = embedder
        self.collection = "industrial_kb"
