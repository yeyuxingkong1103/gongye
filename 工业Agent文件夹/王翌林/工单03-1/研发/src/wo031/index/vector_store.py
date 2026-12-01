# -*- coding: utf-8 -*-
"""任务4：向量知识库（Qdrant/Milvus 语义适配 + NumPy 快照）。

设计
----
* 生产环境写入 Qdrant/Milvus；本机未部署时使用 NumPy 矩阵检索，接口一致，
  并导出 ``points_export.jsonl``（id + vector + payload），可一键导入向量数据库；
* 幂等写入：以 ``(chunk_id, version)`` 去重，同 ID 新版本覆盖旧版本；
* 支持整库快照与回滚，快照元数据写入 ``data/snapshots/snapshot_index.jsonl``；
* Payload 含 ``memory_type=long_term`` 与 ``entity_id``，可按设备/部件/故障码过滤。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from ..common.config import CONFIG
from ..common.embedding import BaseEmbedder, build_embedder
from ..common.utils import append_jsonl, git_sha, json_read, json_write, now_iso


class VectorStore:
    """向量知识库。"""

    def __init__(self, name: str = "anchor", dim: int = CONFIG.EMBED_DIM) -> None:
        self.name = name
        self.dim = dim
        self.backend = "numpy-local（可替换 Qdrant/Milvus）"
        self.payloads: Dict[str, Dict] = {}
        self.vectors: Dict[str, np.ndarray] = {}
        self.versions: Dict[str, str] = {}

    # ---------------- 写入 ----------------
    def upsert(self, chunks: List[Dict], embedder: BaseEmbedder) -> Dict:
        """按 (chunk_id, version) 幂等写入，返回新增/更新/跳过统计。"""
        added = updated = skipped = 0
        fresh: List[Dict] = []
        for chunk in chunks:
            cid = chunk["chunk_id"]
            version = str(chunk.get("version", CONFIG.CHUNK_VERSION))
            if cid in self.payloads and self.versions.get(cid) == version:
                skipped += 1
                continue
            if cid in self.payloads:
                updated += 1
            else:
                added += 1
            fresh.append(chunk)
        if fresh:
            # Parent 仅用于上下文回填，不参与向量检索，省去长文本 Embedding 开销
            to_embed = [c for c in fresh if c.get("level") != "parent"]
            vectors = embedder.encode([c["text"] for c in to_embed], is_query=False) \
                if to_embed else np.zeros((0, self.dim), dtype=np.float32)
            vector_map = {c["chunk_id"]: v for c, v in zip(to_embed, vectors)}
            zero = np.zeros(self.dim, dtype=np.float32)
            for chunk in fresh:
                cid = chunk["chunk_id"]
                self.payloads[cid] = dict(chunk)
                self.vectors[cid] = vector_map.get(cid, zero).astype(np.float32)
                self.versions[cid] = str(chunk.get("version", CONFIG.CHUNK_VERSION))
        return {"added": added, "updated": updated, "skipped": skipped, "total": len(self.payloads)}

    def build(self, chunks: List[Dict], embedder: BaseEmbedder) -> Dict:
        """整库重建（内部仍走幂等 upsert）。"""
        self.payloads, self.vectors, self.versions = {}, {}, {}
        stats = self.upsert(chunks, embedder)
        stats["backend"] = self.backend
        stats["embedder"] = embedder.backend_info()
        stats["config_version"] = CONFIG.config_version()
        return stats

    # ---------------- 检索 ----------------
    def search(self, query_vector: np.ndarray, top_k: int = 3,
               entity_id: Optional[str] = None,
               memory_type: Optional[str] = None,
               level: Optional[str] = None) -> List[Dict]:
        ids = [cid for cid, payload in self.payloads.items()
               if (entity_id is None or payload.get("entity_id") == entity_id)
               and (memory_type is None or payload.get("memory_type") == memory_type)
               and (level is None or payload.get("level") == level)]
        if not ids:
            return []
        matrix = np.vstack([self.vectors[cid] for cid in ids])
        scores = matrix @ query_vector
        order = np.argsort(-scores)[:top_k]
        hits = []
        for idx in order:
            cid = ids[int(idx)]
            hit = dict(self.payloads[cid])
            hit["score"] = round(float(scores[int(idx)]), 6)
            hits.append(hit)
        return hits

    def count(self) -> int:
        return len(self.payloads)

    # ---------------- 持久化 ----------------
    def save(self, path: Optional[Path] = None) -> Path:
        out = Path(path or (CONFIG.INDEX_DIR / f"vectors_{self.name}.npz"))
        out.parent.mkdir(parents=True, exist_ok=True)
        ids = list(self.payloads.keys())
        matrix = np.vstack([self.vectors[cid] for cid in ids]) if ids else np.zeros((0, self.dim), np.float32)
        np.savez_compressed(out, vectors=matrix.astype(np.float32),
                            ids=np.array(ids, dtype="U128"),
                            payloads=np.array(json.dumps(self.payloads, ensure_ascii=False)))
        json_write(out.with_suffix(".meta.json"), self.meta())
        return out

    def load(self, path: Optional[Path] = None) -> "VectorStore":
        source = Path(path or (CONFIG.INDEX_DIR / f"vectors_{self.name}.npz"))
        data = np.load(source, allow_pickle=True)  # 仅加载本流水线生成的 NPZ
        ids = [str(x) for x in data["ids"].tolist()]
        payloads = json.loads(str(data["payloads"].item()))
        self.payloads = payloads
        self.versions = {cid: str(p.get("version", CONFIG.CHUNK_VERSION)) for cid, p in payloads.items()}
        matrix = data["vectors"]
        self.vectors = {cid: matrix[i].astype(np.float32) for i, cid in enumerate(ids)}
        return self

    def meta(self) -> Dict:
        return {
            "collection": f"wo031_{self.name}", "backend": self.backend,
            "dim": self.dim, "count": self.count(),
            "memory_type": "long_term", "config_version": CONFIG.config_version(),
            "commit_sha": git_sha(CONFIG.BASE_DIR), "built_at": now_iso(),
        }

    def export_points(self, path: Optional[Path] = None) -> Path:
        """导出 Qdrant/Milvus 可导入的 points（id/vector/payload）。"""
        out = Path(path or (CONFIG.INDEX_DIR / f"points_{self.name}.jsonl"))
        with out.open("w", encoding="utf-8") as fh:
            for idx, (cid, payload) in enumerate(self.payloads.items()):
                fh.write(json.dumps({
                    "id": idx, "chunk_id": cid,
                    "vector": self.vectors[cid].round(6).tolist(), "payload": payload,
                }, ensure_ascii=False) + "\n")
        return out

    # ---------------- 快照 ----------------
    def snapshot(self, tag: str) -> Path:
        snapshot_dir = CONFIG.SNAPSHOT_DIR / f"{self.name}_{tag}"
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        npz = self.save(snapshot_dir / "vectors.npz")
        record = {"snapshot": str(snapshot_dir.relative_to(CONFIG.BASE_DIR)),
                  "name": self.name, "tag": tag, "count": self.count(),
                  "config_version": CONFIG.config_version(),
                  "commit_sha": git_sha(CONFIG.BASE_DIR), "created_at": now_iso()}
        json_write(snapshot_dir / "snapshot.json", record)
        append_jsonl(CONFIG.SNAPSHOT_DIR / "snapshot_index.jsonl", [record])
        return npz

    def rollback(self, snapshot_dir: Path) -> "VectorStore":
        return self.load(Path(snapshot_dir) / "vectors.npz")


def build_vector_store(strategy: str, embedder: Optional[BaseEmbedder] = None) -> Dict:
    """从 chunks_{strategy}.jsonl 建库，落 NPZ 与 points 导出文件。"""
    chunks = [json.loads(x) for x in
              (CONFIG.INDEX_DIR / f"chunks_{strategy}.jsonl").read_text(encoding="utf-8").splitlines()
              if x.strip()]
    embedder = embedder or build_embedder()
    store = VectorStore(name=strategy)
    stats = store.build(chunks, embedder)
    store.save()
    store.export_points()
    stats["meta"] = store.meta()
    return stats
