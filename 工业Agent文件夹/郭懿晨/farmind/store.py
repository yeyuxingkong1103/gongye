"""向量库（内存实现，接口对齐 Milvus/Qdrant）。

生产态可替换为 Milvus/Qdrant；此处用 numpy 余弦检索模拟 HNSW+Cosine，
保证离线可跑、结果可复现，并实现幂等写入、元数据过滤、快照回滚。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from .embedding import EmbeddingModel
from .models import Chunk


class VectorStore:
    """轻量向量库。

    - 幂等：以 (chunk_id, version) 去重，重复写入只保留最新版本；
    - 过滤：支持按 metadata / entity_id / memory_type 预筛；
    - 快照：可导出/导入，支撑工单04 的增量更新与回滚验证。
    """

    def __init__(self, embedder: Optional[EmbeddingModel] = None) -> None:
        self.embedder = embedder or EmbeddingModel()
        self._chunks: Dict[str, Chunk] = {}      # chunk_id -> Chunk
        self._vectors: Dict[str, np.ndarray] = {}  # chunk_id -> vector
        self._versions: Dict[str, int] = {}      # chunk_id -> version

    def upsert(self, chunks: List[Chunk]) -> int:
        """批量写入，返回实际发生变更的条数（幂等）。"""
        changed = 0
        for chunk in chunks:
            prev_ver = self._versions.get(chunk.chunk_id, 0)
            if chunk.version < prev_ver:
                continue  # 旧版本不回写
            if chunk.version == prev_ver and chunk.chunk_id in self._chunks:
                continue  # 同版本已存在，跳过（幂等）
            self._chunks[chunk.chunk_id] = chunk
            self._vectors[chunk.chunk_id] = self.embedder.encode(chunk.content)
            self._versions[chunk.chunk_id] = chunk.version
            changed += 1
        return changed

    def _match(self, chunk: Chunk, filters: Optional[Dict]) -> bool:
        """按元数据过滤。filters 示例：{"memory_type": "long_term"}。"""
        if not filters:
            return True
        for key, expected in filters.items():
            actual = chunk.metadata.get(key, getattr(chunk, key, None))
            if actual != expected:
                return False
        return True

    def search(
        self, query: str, top_k: int = 3,
        filters: Optional[Dict] = None,
        predicate: Optional[Callable[[Chunk], bool]] = None,
    ) -> List[Tuple[Chunk, float]]:
        """余弦相似度检索，返回 [(Chunk, score)] 降序。"""
        if not self._chunks:
            return []
        qv = self.embedder.encode(query)
        scored: List[Tuple[Chunk, float]] = []
        for cid, chunk in self._chunks.items():
            if not self._match(chunk, filters):
                continue
            if predicate and not predicate(chunk):
                continue
            vec = self._vectors[cid]
            score = float(np.dot(qv, vec))  # 已归一化，点积即余弦
            scored.append((chunk, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def all_chunks(self) -> List[Chunk]:
        """返回全部 Chunk（用于 BM25 建索引）。"""
        return list(self._chunks.values())

    def get_parent(self, parent_id: str) -> Optional[Chunk]:
        """按 parent_id 取回 Parent 上下文。"""
        return self._chunks.get(parent_id)

    def __len__(self) -> int:
        return len(self._chunks)

    # ---------- 快照 / 回滚 ----------
    def snapshot(self, path: Path) -> None:
        """导出快照：Chunk 元数据 + 版本号（向量可重建，不必落盘）。"""
        payload = {
            "count": len(self._chunks),
            "chunks": [c.to_dict() for c in self._chunks.values()],
        }
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def restore(self, path: Path) -> int:
        """从快照恢复，返回恢复条数。"""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        chunks = [Chunk.from_dict(c) for c in payload.get("chunks", [])]
        self._chunks.clear()
        self._vectors.clear()
        self._versions.clear()
        self.upsert(chunks)
        return len(self._chunks)
