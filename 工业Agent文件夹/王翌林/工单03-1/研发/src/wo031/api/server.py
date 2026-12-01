# -*- coding: utf-8 -*-
"""工单03-1 HTTP API（FastAPI）。

统一响应：{"code": 0, "message": "ok", "data": ...}
接口清单见 docs/API.md（含请求/响应 JSON 示例）。
"""
from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .service import KnowledgeService

app = FastAPI(title="工业多模态知识工程 API（工单03-1）", version="1.0.0")
_service: Optional[KnowledgeService] = None


def service() -> KnowledgeService:
    global _service
    if _service is None:
        _service = KnowledgeService()
    return _service


def ok(data, message: str = "ok") -> dict:
    return {"code": 0, "message": message, "data": data}


class SearchRequest(BaseModel):
    query: str = Field(..., description="自然语言问题或工业短码")
    top_k: int = Field(3, ge=1, le=20, description="返回条数")
    entity_id: str = Field("", description="实体过滤：设备/部件/故障码")


class ParseRequest(BaseModel):
    path: str = Field(..., description="相对 data/knowledge 的文件路径")


class SnapshotRequest(BaseModel):
    tag: str = Field("manual", description="快照标签")


@app.get("/health")
def health():
    return ok({"status": "up", "service": "wo031-knowledge-api"})


@app.get("/api/v1/assets")
def list_assets(category: str = "", limit: int = 100):
    rows = service().assets(category, limit)
    return ok({"total": len(rows), "items": rows})


@app.get("/api/v1/assets/{doc_id}")
def trace_asset(doc_id: str):
    row = service().trace(doc_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"资产 {doc_id} 不存在")
    return ok(row)


@app.get("/api/v1/knowledge")
def query_knowledge(fault_code: str = "", component: str = "", limit: int = 50):
    rows = service().knowledge(fault_code, component, limit)
    return ok({"total": len(rows), "items": rows})


@app.post("/api/v1/knowledge/search")
def search_knowledge(req: SearchRequest):
    hits = service().search(req.query, req.top_k, req.entity_id)
    return ok({"query": req.query, "hits": hits})


@app.get("/api/v1/review/queue")
def review_queue(limit: int = 100):
    rows = service().review_queue(limit)
    return ok({"total": len(rows), "items": rows})


@app.get("/api/v1/graph/fault/{code}")
def graph_fault(code: str):
    facts = service().graph_fault(code)
    if not facts.get("found"):
        raise HTTPException(status_code=404, detail=f"图谱中未找到故障码 {code}")
    return ok(facts)


@app.get("/api/v1/graph/component/{name}")
def graph_component(name: str):
    return ok(service().graph_component(name))


@app.get("/api/v1/metrics")
def metrics():
    return ok(service().metrics())


@app.post("/api/v1/snapshot")
def create_snapshot(req: SnapshotRequest):
    return ok(service().snapshot(req.tag))


@app.post("/api/v1/parse")
def parse_document(req: ParseRequest):
    from ..common.config import CONFIG
    from ..ingest.parser import DocumentParser

    target = (CONFIG.KNOWLEDGE_DIR / req.path).resolve()
    if CONFIG.KNOWLEDGE_DIR.resolve() not in target.parents:
        raise HTTPException(status_code=400, detail="路径必须位于 data/knowledge 下")
    if not target.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    parser = DocumentParser()
    result = parser.parse(target, "DOC-API-" + target.stem[:8], req.path)
    artifact = parser.save(result)
    return ok({"doc_id": result["doc_id"], "page_count": result["page_count"],
               "sections": len(result["sections"]), "tables": len(result["tables"]),
               "images": len(result["images"]),
               "artifact": str(artifact.relative_to(CONFIG.BASE_DIR))})
