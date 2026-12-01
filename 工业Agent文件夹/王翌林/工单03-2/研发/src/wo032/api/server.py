# -*- coding: utf-8 -*-
"""工业增强 RAG HTTP 服务（FastAPI）。

统一响应结构 ``{"code": 0, "message": "ok", "data": {...}}``；
默认使用 graphrag 配置（可用环境变量 ``WO32_API_CONFIG`` 切换 hybrid/baseline）。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from ..common.config import CONFIG
from ..common.utils import json_read
from ..retrieval.service import RAGService

DEFAULT_CONFIG = os.getenv("WO32_API_CONFIG", "graphrag")


class QueryRequest(BaseModel):
    query: str = Field(..., description="自然语言问题（可含工业黑话）")
    top_k: int = Field(3, ge=1, le=10)
    use_cache: bool = True
    trace_id: str = ""


class ReuseRequest(BaseModel):
    query: str
    top_k: int = Field(3, ge=1, le=10)


def create_app(config_name: Optional[str] = None) -> FastAPI:
    app = FastAPI(title="工业混合检索与图谱增强引擎", version="1.0.0")
    app.state.config_name = config_name or DEFAULT_CONFIG
    app.state.service: Optional[RAGService] = None

    def service() -> RAGService:
        if app.state.service is None:
            app.state.service = RAGService(app.state.config_name)
        return app.state.service

    @app.on_event("startup")
    async def _startup() -> None:
        service()

    def ok(data) -> dict:
        return {"code": 0, "message": "ok", "data": data}

    @app.get("/health")
    async def health() -> dict:
        svc = service()
        return ok({"status": "up", "service": "wo032-retrieval-api",
                   "config": app.state.config_name, "config_version": svc.cfg["config_version"],
                   "commit_sha": svc.commit_sha})

    @app.post("/api/v1/rewrite")
    async def rewrite(req: ReuseRequest) -> dict:
        result = service().rewriter.rewrite(req.query)
        return ok(result.to_dict())

    @app.post("/api/v1/search")
    async def search(req: QueryRequest) -> dict:
        result = await service().answer(req.query, top_k=req.top_k,
                                        use_cache=req.use_cache, trace_id=req.trace_id)
        return ok(result)

    @app.post("/api/v1/knowledge/search")
    async def knowledge_search(req: QueryRequest) -> dict:
        """兼容工单02/03-1 前端调用路径。"""
        result = await service().answer(req.query, top_k=req.top_k,
                                        use_cache=req.use_cache, trace_id=req.trace_id)
        return ok({"query": req.query, "hits": result["hits"],
                   "trace_id": result["trace_id"], "answer": result["answer"],
                   "graph": result["graph"], "timings": result["timings"],
                   "reranker_status": result["reranker_status"]})

    @app.post("/api/v1/diagnose")
    async def diagnose(req: QueryRequest) -> dict:
        result = await service().answer(req.query, top_k=req.top_k,
                                        use_cache=req.use_cache, trace_id=req.trace_id)
        return ok({"trace_id": result["trace_id"], "answer": result["answer"],
                   "hits": result["hits"], "graph": result["graph"],
                   "entities": result["rewrite"]["entities"],
                   "candidates": result["rewrite"]["candidates"],
                   "injections": result["rewrite"]["injections"],
                   "cost": result["cost"], "config_version": result["config_version"]})

    @app.get("/api/v1/graph/fault/{code}")
    async def graph_fault(code: str) -> dict:
        svc = service()
        if svc.graph is None:
            raise HTTPException(status_code=400, detail="当前配置未启用图谱增强")
        facts = svc.graph.facts_for_query({"fault_codes": [code]})
        if not facts.get("found"):
            raise HTTPException(status_code=404, detail=f"图谱中无故障码 {code}")
        return ok(facts)

    @app.get("/api/v1/metrics")
    async def metrics() -> dict:
        return ok(service().metrics())

    @app.get("/api/v1/traces/{trace_id}")
    async def trace(trace_id: str) -> dict:
        record = service().get_trace(trace_id)
        if not record:
            raise HTTPException(status_code=404, detail="trace 不存在或已入库")
        return ok(record)

    @app.get("/api/v1/badcases")
    async def badcases(limit: int = Query(50, ge=1, le=200)) -> dict:
        path = Path(CONFIG.EVAL_DIR / "badcase_report.json")
        data = json_read(path, default={"badcases": []})
        items = data.get("badcases", [])[:limit]
        return ok({"total": len(data.get("badcases", [])), "items": items})

    @app.post("/api/v1/traces/flush")
    async def flush_traces() -> dict:
        count = service().persist_traces()
        return ok({"flushed": count, "storage": service().trace_store.backend})

    return app


app = create_app()
