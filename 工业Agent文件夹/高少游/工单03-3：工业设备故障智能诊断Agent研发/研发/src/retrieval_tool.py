# -*- coding: utf-8 -*-
"""案例检索工具：复用混合检索，返回证据结构。"""
from pathlib import Path
from src.hybrid import HybridSearch

_cache = {}


def search_cases(query, k=3):
    if "engine" not in _cache:
        root = Path(__file__).resolve().parents[1]
        from rag.kb import load_docs
        from rag.chunker import parent_child_chunks
        chunks = []
        for d in load_docs(root / "data" / "knowledge_base"):
            chunks += parent_child_chunks(d)
        _cache["engine"] = HybridSearch(chunks)
    recs = _cache["engine"].search(query, k, rerank=True)
    return [{"kind": "retrieval", "ref": f"{r['meta']['doc_name']}#{r['meta'].get('section', '')}",
             "content": r["text"][:160], "score": round(float(r.get("rerank_score", r["score"])), 3)}
            for r in recs]
