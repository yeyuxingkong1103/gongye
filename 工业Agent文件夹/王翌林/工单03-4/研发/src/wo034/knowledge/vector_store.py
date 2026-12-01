# -*- coding: utf-8 -*-
"""向量知识库：Milvus/Qdrant 语义，本机降级为 NumPy 哈希向量检索。

嵌入方式：字符 + 二元组特征哈希到 256 维并 L2 归一化，无需下载模型；
真实部署替换 ``embed()`` 即可接入 bge-m3 / text-embedding-3 等模型。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import json_read, json_write

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

DIM = 256


class NumpyVectorStore:
    """增量向量库（带快照/回滚）。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else CONFIG.KNOWLEDGE_DIR / "vectors" / "cases.json"
        self.cases: Dict[str, Dict] = {}
        self._load()

    def _load(self) -> None:
        data = json_read(self.path, default={}) or {}
        for key, item in (data.get("cases") or {}).items():
            self.cases[key] = item

    def save(self) -> None:
        json_write(self.path, {"backend": "numpy-hash-vector", "dim": DIM,
                               "cases": self.cases})

    @staticmethod
    def embed(text: str) -> List[float]:
        vec = [0.0] * DIM
        clean = "".join(str(text or "").lower().split())
        tokens = list(clean) + [clean[i:i + 2] for i in range(len(clean) - 1)]
        for token in tokens:
            idx = hash(token) % DIM
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    @staticmethod
    def _cosine(a: List[float], b: List[float]) -> float:
        if np is not None:
            va, vb = np.array(a, dtype=float), np.array(b, dtype=float)
            denom = (np.linalg.norm(va) * np.linalg.norm(vb)) or 1.0
            return float(va.dot(vb) / denom)
        return sum(x * y for x, y in zip(a, b))

    def add(self, case: Dict) -> Dict:
        case_id = case["case_id"]
        text = " ".join(str(case.get(k, "")) for k in
                        ("device_id", "fault_code", "fault_type", "phenomenon",
                         "confirmed_root_cause", "prevention"))
        text += " " + " ".join(case.get("measures") or [])
        self.cases[case_id] = {"case": case, "vector": self.embed(text),
                               "updated_at": case.get("created_at")}
        self.save()
        return self.cases[case_id]

    def search(self, query: str, top_k: int = 3) -> List[Dict]:
        qv = self.embed(query)
        scored = [{"case_id": key, "score": round(self._cosine(qv, item["vector"]), 4),
                   "case": item["case"]} for key, item in self.cases.items()]
        scored.sort(key=lambda x: -x["score"])
        return scored[:top_k]

    def max_similarity(self, case: Dict) -> Dict:
        text = " ".join(str(case.get(k, "")) for k in
                        ("device_id", "fault_code", "fault_type", "phenomenon",
                         "confirmed_root_cause")) + " " + " ".join(case.get("measures") or [])
        hits = self.search(text, top_k=1)
        return hits[0] if hits else {"case_id": None, "score": 0.0}

    def snapshot(self) -> Dict:
        return json.loads(json.dumps(self.cases, ensure_ascii=False))

    def restore(self, snapshot: Dict) -> None:
        self.cases = json.loads(json.dumps(snapshot, ensure_ascii=False))
        self.save()

    def remove(self, case_id: str) -> None:
        self.cases.pop(case_id, None)
        self.save()

    def stats(self) -> Dict:
        return {"backend": "numpy-hash-vector" if np is not None else "python-dot",
                "dim": DIM, "cases": len(self.cases), "path": str(self.path)}
