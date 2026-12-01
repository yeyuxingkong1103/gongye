"""Dense 向量检索（工单02 / 03-2）。

按分块策略检索；Parent-Child 模式下用 Child 精确召回，再补全 Parent 上下文。
"""
from __future__ import annotations

from industrial_diag.kb.embedder import get_embedder
from industrial_diag.kb.vector_store import VectorStore, get_vector_store


class DenseRetriever:
    def __init__(self, strategy: str = "anchor", vs: VectorStore | None = None,
                 top_k: int = 20) -> None:
        self.strategy = strategy
        self.vs = vs or get_vector_store()
        self.top_k = top_k
        self.embedder = get_embedder()

    def search(self, query: str, top_k: int | None = None,
               filter: dict | None = None) -> list[dict]:
        k = top_k or self.top_k
        # Parent-Child：在 child 上召回，再补 parent
        target = "child" if self.strategy == "parent_child" else self.strategy
        qvec = self.embedder.embed_query(query)
        hits = self.vs.search(qvec, top_k=k, filter=filter, strategy=target)
        if self.strategy == "parent_child":
            for h in hits:
                pid = h["chunk"].get("parent_id")
                if pid:
                    parent = self.vs.get_parent(pid)
                    if parent:
                        h["parent_context"] = parent.get("text", "")
                        h["chunk"]["parent_text"] = parent.get("text", "")
        return hits
