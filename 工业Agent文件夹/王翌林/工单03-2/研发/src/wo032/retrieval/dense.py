# -*- coding: utf-8 -*-
"""Dense 语义召回：复用 03-1 已落库的 bge 向量（NPZ），Top-K 余弦检索。"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from ..common.config import CONFIG


class DenseIndex:
    """NumPy 向量检索（与 Qdrant/Milvus 同语义接口）。"""

    def __init__(self, strategy: str = "anchor") -> None:
        self.strategy = strategy
        self.ids: List[str] = []
        self.payloads: Dict[str, Dict] = {}
        self.matrix: Optional[np.ndarray] = None
        self.backend = "numpy-local（可替换 Qdrant/Milvus）"

    def load(self) -> "DenseIndex":
        data = np.load(CONFIG.VECTORS[self.strategy], allow_pickle=True)
        self.ids = [str(x) for x in data["ids"].tolist()]
        import json

        self.payloads = json.loads(str(data["payloads"].item()))
        self.matrix = data["vectors"].astype(np.float32)
        return self

    def ensure(self) -> "DenseIndex":
        return self if self.matrix is not None else self.load()

    def search(self, query_vector: np.ndarray, top_k: int = 20) -> List[Dict]:
        self.ensure()
        scores = self.matrix @ query_vector.astype(np.float32)
        order = np.argsort(-scores)[:max(1, top_k)]
        hits = []
        for rank, idx in enumerate(order, start=1):
            cid = self.ids[int(idx)]
            hit = dict(self.payloads[cid])
            hit["dense_score"] = round(float(scores[int(idx)]), 6)
            hit["dense_rank"] = rank
            hit["chunk_id"] = cid
            hits.append(hit)
        return hits

    def count(self) -> int:
        self.ensure()
        return len(self.ids)
