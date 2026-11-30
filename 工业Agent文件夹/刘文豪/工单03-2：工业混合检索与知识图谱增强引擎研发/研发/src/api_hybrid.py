"""工单5（03-2）—— 增强检索 API（FastAPI）。

兼容工单02 问答前端，返回 Top-3、各路分数、图谱证据、reranker 状态。
启动：uvicorn api_hybrid:app --port 8005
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
from pydantic import BaseModel, Field        # noqa: E402
from hybrid_retriever import HybridRetriever  # noqa: E402

app = FastAPI(title="工业增强检索 API", version="1.0.0")
_retriever: Optional[HybridRetriever] = None


class QueryRequest(BaseModel):
    query: str = Field(..., description="故障描述/工业短码")
    top_k: int = Field(3, ge=1, le=10)
    use_cache: bool = True


def get_retriever() -> HybridRetriever:
    global _retriever
    if _retriever is None:
        _retriever = HybridRetriever().build()
    return _retriever


@app.get("/health")
def health() -> dict:
    r = get_retriever()
    return {"status": "ok", "chunks": len(r.chunks)}


@app.post("/api/retrieval/query")
async def query(req: QueryRequest) -> dict:
    """混合检索：黑话改写→双路并发→RRF→图谱→Reranker→Top-3。"""
    res = await get_retriever().retrieve_async(req.query, req.top_k, req.use_cache)
    return res.to_dict()
