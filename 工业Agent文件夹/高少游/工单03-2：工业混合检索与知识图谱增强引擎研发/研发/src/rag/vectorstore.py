# -*- coding: utf-8 -*-
"""轻量向量库：内存 + JSON 持久化，支持幂等写入与快照。"""
import json, os
import numpy as np


class VectorStore:
    def __init__(self, dim=1024):
        self.dim = dim
        self.ids, self.texts, self.metas = [], [], []
        self.mat = np.zeros((0, dim), dtype=np.float32)

    def upsert(self, chunks):
        """chunks: [{chunk_id, text, meta, vector, version}]，以 chunk_id+version 去重。"""
        seen = {(m.get("chunk_id"), m.get("version", 1)) for m in self.metas}
        add = [c for c in chunks if (c["chunk_id"], c.get("version", 1)) not in seen]
        if not add:
            return 0
        self.ids += [c["chunk_id"] for c in add]
        self.texts += [c["text"] for c in add]
        self.metas += [c["meta"] for c in add]
        self.mat = np.vstack([self.mat, np.asarray([c["vector"] for c in add], dtype=np.float32)])
        return len(add)

    def search(self, vec, k=3, where=None):
        if not len(self.ids):
            return []
        q = np.asarray(vec, dtype=np.float32)
        scores = self.mat @ q / (np.linalg.norm(self.mat, axis=1) * (np.linalg.norm(q) + 1e-9) + 1e-9)
        order = np.argsort(-scores)
        out = []
        for i in order:
            m = self.metas[i]
            if where and not all(m.get(k2) == v2 for k2, v2 in where.items()):
                continue
            out.append({"chunk_id": self.ids[i], "text": self.texts[i],
                        "score": float(scores[i]), "meta": m})
            if len(out) >= k:
                break
        return out

    def save(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.save(path + ".npy", self.mat)
        with open(path + ".json", "w", encoding="utf-8") as f:
            json.dump({"ids": self.ids, "texts": self.texts, "metas": self.metas}, f, ensure_ascii=False)

    @classmethod
    def load(cls, path, dim=1024):
        s = cls(dim)
        s.mat = np.load(path + ".npy")
        with open(path + ".json", encoding="utf-8") as f:
            d = json.load(f)
        s.ids, s.texts, s.metas = d["ids"], d["texts"], d["metas"]
        return s
