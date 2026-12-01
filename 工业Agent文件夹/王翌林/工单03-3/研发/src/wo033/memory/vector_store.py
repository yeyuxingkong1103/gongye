# -*- coding: utf-8 -*-
"""长期记忆向量库：复用 03-1 的 bge-large-zh-v1.5 向量空间（1024 维），
按 entity_id + memory_type 过滤后做余弦检索；本机无模型时使用哈希向量降级。

记录含 memory_id / entity_id / memory_type / device_id / source / source_type=MEMORY /
created_at / expire_at，支持按 ID 追溯与过期归档。
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from ..common.config import CONFIG
from ..common.utils import json_read, jsonl_read, jsonl_rewrite, now_iso, sha1_text
from ..common.utils import stable_hash

DIM = 1024


class HashVector:
    """离线降级向量：字符二元组哈希到 1024 维并归一化（仅用于同构演示）。"""

    name = "hash-1024"

    @staticmethod
    def encode(texts: List[str]) -> np.ndarray:
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            compact = "".join((text or "").split())
            for n in (1, 2):
                for i in range(max(1, len(compact) - n + 1)):
                    gram = compact[i:i + n]
                    idx = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16) % DIM
                    out[row, idx] += 1.0
            norm = float(np.linalg.norm(out[row])) or 1.0
            out[row] /= norm
        return out


class MemoryVectorStore:
    """长期记忆向量存储：负责加载、去重写入、持久化及按实体过滤的相似检索。"""
    def __init__(self, path: Optional[Path] = None) -> None:
        self.dir = CONFIG.MEMORY_DIR
        self.npz_path = Path(path or self.dir / "vector_memory.npz")
        self.records_path = self.dir / "vector_records.jsonl"
        self.meta_path = self.dir / "vector_memory.meta.json"
        self._lock = threading.Lock()
        self.records: List[Dict] = jsonl_read(self.records_path)
        self.vectors: np.ndarray = np.zeros((0, DIM), dtype=np.float32)
        if self.npz_path.exists():
            try:
                self.vectors = np.load(self.npz_path)["vectors"].astype(np.float32)
            except Exception:
                self.vectors = np.zeros((0, DIM), dtype=np.float32)
        self.embedder = None
        self.embed_backend = "hash-1024"
        self._try_bge()

    def _try_bge(self) -> None:
        try:  # 与 03-2 共用同一模型实例，避免重复加载
            import sys

            if CONFIG.WO032_SRC not in sys.path:
                sys.path.insert(0, CONFIG.WO032_SRC)
            from wo032.common.embedding import build_embedder  # type: ignore

            embedder = build_embedder()
            if getattr(embedder, "dim", 0) == DIM:
                self.embedder = embedder
                self.embed_backend = embedder.name
        except Exception:
            self.embedder = None

    def _encode(self, texts: List[str]) -> np.ndarray:
        if self.embedder is not None:
            try:
                return np.asarray(self.embedder.encode(texts, is_query=False)).astype(np.float32)
            except Exception:
                pass
        return HashVector.encode(texts)

    def add(self, items: List[Dict]) -> Dict:
        """items: text/entity_id/memory_type/device_id/source/summary/expire_at。"""
        new_items, existing_ids = [], set()
        with self._lock:
            hashes = {r["content_hash"] for r in self.records}
            for item in items:
                content_hash = stable_hash({"t": item["text"], "e": item.get("entity_id"),
                                            "m": item.get("memory_type")})
                if content_hash in hashes:
                    existing_ids.add(content_hash)
                    continue
                hashes.add(content_hash)
                new_items.append({**item, "content_hash": content_hash,
                                  "memory_id": item.get("memory_id") or f"MEM-{content_hash[:12]}",
                                  "source_type": "MEMORY", "created_at": item.get("created_at") or now_iso()})
            if not new_items:
                self._save_meta()
                return {"added": 0, "dedup": len(existing_ids), "backend": self.embed_backend}
            vectors = self._encode([i["text"] for i in new_items])
            self.vectors = np.vstack([self.vectors, vectors]) if len(self.vectors) else vectors
            self.records.extend({k: v for k, v in item.items() if k != "text"} | {"text": item["text"]}
                                for item in new_items)
            self._persist()
        return {"added": len(new_items), "dedup": len(existing_ids), "backend": self.embed_backend}

    def _persist(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(self.npz_path, vectors=self.vectors)
        jsonl_rewrite(self.records_path, self.records)
        self._save_meta()

    def _save_meta(self) -> None:
        meta = {"backend": self.embed_backend, "dim": DIM, "count": len(self.records),
                "updated_at": now_iso(),
                "base": "工单03-1 向量库同构（bge-large-zh-v1.5 / 1024 维）",
                "file": str(self.npz_path.name)}
        self.meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def search(self, query: str, entity_id: str = "", memory_type: str = "",
               top_k: int = 3) -> List[Dict]:
        if not self.records or not query:
            return []
        candidates = [(idx, rec) for idx, rec in enumerate(self.records)
                      if (not entity_id or rec.get("entity_id") == entity_id)
                      and (not memory_type or rec.get("memory_type") == memory_type)]
        if not candidates:
            return []
        query_vec = self._encode([query])[0]
        rows = []
        for idx, rec in candidates:
            if idx >= len(self.vectors):
                continue
            score = float(np.dot(query_vec, self.vectors[idx]))
            rows.append((score, rec))
        rows.sort(key=lambda x: -x[0])
        return [{**rec, "score": round(score, 4), "source_type": "MEMORY"} for score, rec in rows[:top_k]]

    def stats(self) -> Dict:
        return {"backend": self.embed_backend, "dim": DIM, "records": len(self.records),
                "vectors": int(self.vectors.shape[0]),
                "entities": len({r.get("entity_id") for r in self.records})}
