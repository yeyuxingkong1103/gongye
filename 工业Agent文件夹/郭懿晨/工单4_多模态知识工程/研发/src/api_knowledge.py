"""工单4（03-1）—— 知识工程查询 API（FastAPI）。

提供图谱五元组查询与锚点检索，用于演示与 JMeter 压测。
启动：uvicorn api_knowledge:app --port 8004
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI                  # noqa: E402
from farmind.text import AnchorChunker       # noqa: E402
from farmind.store import VectorStore        # noqa: E402
from graph_builder import FiveTupleGraphBuilder  # noqa: E402

app = FastAPI(title="工业知识工程 API", version="1.0.0")
_state = {"graph": None, "store": None}


def _init() -> None:
    """惰性初始化图谱与向量库。"""
    if _state["graph"] is None:
        _state["graph"] = FiveTupleGraphBuilder().build()
        store = VectorStore()
        store.upsert(AnchorChunker().chunk_all())
        _state["store"] = store


@app.get("/health")
def health() -> dict:
    _init()
    return {"status": "ok", "graph_nodes": _state["graph"].stats()["nodes"],
            "chunks": len(_state["store"])}


@app.get("/api/knowledge/graph/query")
def graph_query(code: str = "ERR04") -> dict:
    """按故障码查询五元组溯源。"""
    _init()
    g = _state["graph"]
    return {"fault_code": code, "root_causes": g.query_root_causes(code),
            "measures": g.query_measures(code), "spares": g.query_spares(code)}


@app.get("/api/knowledge/search")
def search(q: str, top_k: int = 3) -> dict:
    """锚点切块检索。"""
    _init()
    hits = _state["store"].search(q, top_k=top_k)
    return {"query": q, "results": [
        {"source": c.source, "section": c.section, "score": round(s, 4)}
        for c, s in hits]}
