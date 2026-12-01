# -*- coding: utf-8 -*-
"""MVP HTTP 接口（FastAPI）。

提供标准 HTTP JSON 接口，便于 JMeter / 压测脚本 / 第三方系统集成：
    POST /api/v1/query   单轮问答（返回回答 + Top-3 召回明细）
    GET  /api/v1/health  健康检查
    GET  /api/v1/stats   索引与模型信息
"""
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .config import Config
from .pipeline import RAGPipeline

app = FastAPI(title="工业故障诊断 MVP API", version="1.0.0")
_PIPELINE: Optional[RAGPipeline] = None


class QueryRequest(BaseModel):
    query: str = Field(..., description="用户问题，支持自然语言或工业短码", examples=["PLC 的 BF 红灯亮是什么意思？"])
    top_k: int = Field(Config.TOP_K, ge=1, le=10, description="检索深度，基线固定 3")
    include_text: bool = Field(True, description="是否在响应中返回召回片段原文")


class ChunkItem(BaseModel):
    chunk_id: str
    doc_id: str
    section: str
    score: float
    length: int
    text: Optional[str] = None


class QueryResponse(BaseModel):
    query: str
    answer: str
    latency_ms: float
    embed_ms: float
    search_ms: float
    generate_ms: float
    tokens_in: int
    tokens_out: int
    backend: str
    retrieved_chunks: List[ChunkItem]


def get_pipeline() -> RAGPipeline:
    global _PIPELINE
    if _PIPELINE is None:
        _PIPELINE = RAGPipeline.load_default()
    return _PIPELINE


@app.on_event("startup")
def _warmup() -> None:
    try:
        get_pipeline()
    except Exception:
        # 允许在索引未构建时启动，由具体请求返回明确错误
        pass


@app.get("/api/v1/health")
def health() -> Dict:
    try:
        p = get_pipeline()
        return {"status": "ok", "index_points": p.store.count()}
    except Exception as exc:
        return {"status": "degraded", "detail": str(exc)}


@app.get("/api/v1/stats")
def stats() -> Dict:
    p = get_pipeline()
    return {
        "index_points": p.store.count(),
        "embed_model": Config.EMBED_MODEL,
        "embed_dim": Config.EMBED_DIM,
        "top_k": p.top_k,
        "generator": p.generator.name,
    }


@app.post("/api/v1/query", response_model=QueryResponse)
def query(req: QueryRequest) -> QueryResponse:
    try:
        p = get_pipeline()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"流水线未就绪：{exc}")
    result = p.query(req.query, top_k=req.top_k)
    chunks = []
    for h in result.hits:
        d = h.to_dict()
        chunks.append(
            ChunkItem(
                chunk_id=d["chunk_id"], doc_id=d["doc_id"], section=d["section"],
                score=d["score"], length=d["length"], text=d["text"] if req.include_text else None,
            )
        )
    return QueryResponse(
        query=result.query, answer=result.answer, latency_ms=round(result.latency_ms, 2),
        embed_ms=round(result.embed_ms, 2), search_ms=round(result.search_ms, 2),
        generate_ms=round(result.generate_ms, 2), tokens_in=result.tokens_in,
        tokens_out=result.tokens_out, backend=result.backend, retrieved_chunks=chunks,
    )
