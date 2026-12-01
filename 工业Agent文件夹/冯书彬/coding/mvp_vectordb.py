"""内存余弦向量索引（Milvus HNSW + Cosine 的离线等价实现）。

职责：保存 chunk 向量并执行 Dense-only Top-K 检索，返回相似度与原文。
说明：IN_MEMORY_COSINE_INDEX，采用穷举余弦计算保证结果可复现；
      与 HNSW 近似检索在 Top-3 结果上等价，但不冒称真实 Milvus 实例。
"""
import json
from pathlib import Path
from typing import Dict, List

from mvp_config import MvpConfig
from mvp_embedder import CharHashEmbedder


class MemoryVectorDB:
    """以 JSON 持久化的内存向量库，支持按余弦相似度取 Top-K。"""

    def __init__(self, embedder: CharHashEmbedder = None) -> None:
        """初始化空索引。"""
        self.embedder = embedder or CharHashEmbedder()
        self.records: List[Dict] = []

    def add(self, chunk_id: str, source_doc: str, section: str,
            text: str) -> None:
        """写入一条 chunk 记录及其 1024 维向量。"""
        self.records.append({
            "chunk_id": chunk_id,
            "source_doc": source_doc,
            "section": section,
            "text": text,
            "char_len": len(text),
            "vector": self.embedder.embed(text),
        })

    def search(self, query: str, top_k: int = MvpConfig.TOP_K) -> List[Dict]:
        """对 query 执行单路稠密检索，返回 Top-K 及相似度分数。"""
        qvec = self.embedder.embed(query)
        scored = []
        for rec in self.records:
            score = self.embedder.cosine(qvec, rec["vector"])
            scored.append({
                "chunk_id": rec["chunk_id"],
                "source_doc": rec["source_doc"],
                "section": rec["section"],
                "text": rec["text"],
                "char_len": rec["char_len"],
                "similarity": round(score, 4),
            })
        scored.sort(key=lambda x: (-x["similarity"], x["chunk_id"]))
        return scored[:top_k]

    def save(self, path: Path) -> None:
        """将索引序列化到 JSON（向量以 float 列表保存，便于审计）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.records, ensure_ascii=False),
                        encoding="utf-8")

    def load(self, path: Path) -> None:
        """从 JSON 恢复索引。"""
        self.records = json.loads(path.read_text(encoding="utf-8"))

    def __len__(self) -> int:
        """返回已入库 chunk 数量。"""
        return len(self.records)
