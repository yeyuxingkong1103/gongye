# -*- coding: utf-8 -*-
"""FastAPI 服务：混合检索与诊断问答的演示接口。"""
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import config
from ..data import KnowledgeBase
from ..engine import DiagnosisEngine
from ..utils import read_json

app = FastAPI(title="工业混合检索与知识图谱增强引擎", version="0.2.0")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
KB = KnowledgeBase()
ENGINE = DiagnosisEngine(KB, use_cache=True)


class QueryBody(BaseModel):
    """问答请求体。"""
    query: str
    topk: int = config.FINAL_TOP_K


class RawQuery(BaseModel):
    """仅改写请求体。"""
    query: str


@app.get("/api/health")
def health() -> Dict[str, Any]:
    """健康检查 + 索引规模。"""
    return {"status": "ok", "service": "hybrid-retrieval-03-2", "version": config.VERSION_TAG,
            "parents": len(KB.parents), "children": len(KB.children), "golden": len(KB.golden)}


@app.post("/api/query")
async def query(body: QueryBody) -> Dict[str, Any]:
    """端到端诊断：改写 → 召回 → 精排 → 答案。"""
    result = await ENGINE.answer(body.query, topk=body.topk)
    rewrite = await ENGINE.rewriter.rewrite(body.query)
    return {
        "query": body.query,
        "rewrite": rewrite.to_dict(),
        "answer": result.answer,
        "citations": result.citations,
        "safety_notice": result.safety_notice,
        "metrics": {
            "latency_ms": result.latency_ms, "context_tokens": result.context_tokens,
            "total_tokens": result.total_tokens, "cache_hit": result.cache_hit,
            "blocked": result.blocked, "stage_ms": result.stage_ms,
        },
    }


@app.post("/api/rewrite")
async def rewrite(body: RawQuery) -> Dict[str, Any]:
    """只观察改写结果，便于排查黑话覆盖。"""
    result = await ENGINE.rewriter.rewrite(body.query)
    return result.to_dict()


@app.get("/api/retrieve")
async def retrieve(q: str, topk: int = config.FINAL_TOP_K) -> Dict[str, Any]:
    """只召回不生成答案，返回候选块与七维特征。"""
    rewrite = await ENGINE.rewriter.rewrite(q)
    hits, stage = await ENGINE.retriever.retrieve(rewrite.normalized_query, rewrite.entities, topk)
    return {
        "query": q, "rewrite": rewrite.to_dict(), "stage_ms": stage,
        "hits": [{
            "rank": index, "chunk_id": hit.parent_id, "section": hit.section,
            "doc_id": hit.doc_id, "score": hit.rerank_score, "features": hit.features,
            "text": hit.text[:400],
        } for index, hit in enumerate(hits, start=1)],
    }


@app.get("/api/metrics")
def metrics() -> Dict[str, Any]:
    """离线评测指标（缺失时返回空对象，前端显示“待运行”）。"""
    return {
        "metrics": read_json(config.OUT_DIR / "metrics.json", {}),
        "hit3": read_json(config.OUT_DIR / "hit3_compare.json", {}),
        "cache": ENGINE.cache.stats() if ENGINE.cache else {},
    }


@app.get("/api/badcase")
def badcase() -> Dict[str, Any]:
    """Badcase 清单：基线错、增强对，以及仍待优化项。"""
    return read_json(config.OUT_DIR / "badcase.json", {})


@app.get("/api/reports")
def reports() -> Dict[str, Any]:
    """改写回归、注入拦截报告。"""
    return {
        "rewrite": read_json(config.OUT_DIR / "rewrite_report.json", {}),
        "security": read_json(config.OUT_DIR / "security_report.json", {}),
    }


@app.get("/api/cache")
def cache() -> Dict[str, Any]:
    """缓存运行态统计 + 离线缓存基准。"""
    return {"runtime": ENGINE.cache.stats() if ENGINE.cache else {},
            "benchmark": read_json(config.OUT_DIR / "cache_report.json", {})}


@app.get("/api/golden")
def golden(limit: int = 20) -> List[Dict]:
    """Golden Set 样例。"""
    return KB.golden[:limit]


@app.get("/")
def index():
    """演示控制台首页。"""
    return FileResponse(WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
