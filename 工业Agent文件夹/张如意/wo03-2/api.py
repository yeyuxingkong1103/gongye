"""工单03-2 API：工业混合检索与知识图谱增强引擎。"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fastapi import APIRouter
from pydantic import BaseModel

from common.config import RERANK_TIMEOUT
from common.trace import Tracer
from graph import get_engine
from hybrid import (INDEX_VERSION, Index, _run, get_index, rerank_async, retrieve)
from slang import CONFIG_VERSION as REWRITE_VERSION, REDIS, rewrite_sync, strip_injection
from eval import analysis, evaluate

META = {
    "id": "wo03-2",
    "track": "intelligence",
    "title": "工单03-2 · 工业混合检索与知识图谱增强引擎",
    "work_order": "工单03-2：工业混合检索与知识图谱增强引擎研发.pdf",
    "opening": "黑话改写+Dense/BM25并发+RRF+Reranker+图谱五元组增强，Top-3可追溯、可降级、可评测",
    "samples": [
        {"q": "主起升汇川变频器跳红灯报04，设备启动不了，怎么处理？",
         "expect": "ERR04保留不被ERR02盖过，Top-3含案例与IGBT/安全步骤"},
        {"q": "PLC从站红灯闪烁掉线，怎么排查？",
         "expect": "黑话改写为PROFINET通信中断，BF红灯精确匹配"},
        {"q": "挂牌上锁的原则是什么？", "expect": "安全锚点命中红线十条，关系路径与来源可追溯"},
    ],
    "acceptance": [
        {"item": "黑话映射/注入剥离/Redis缓存TTL", "method": "POST /api/wo03-2/slang"},
        {"item": "Dense+BM25并发与p50/p95", "method": "POST /api/wo03-2/retrieve"},
        {"item": "RRF+Reranker超时/重试/降级", "method": "POST /api/wo03-2/rerank"},
        {"item": "图谱增强与Top-3逐条对照评测", "method": "POST /api/wo03-2/graph; GET /api/wo03-2/eval"},
    ],
}

router = APIRouter(prefix="/api/wo03-2", tags=["wo03-2"])
_CACHE: dict = {}
_index: Index | None = None


def _idx() -> Index:
    global _index
    if _index is None:
        _index = get_index()
    return _index


class QueryReq(BaseModel):
    query: str
    use_cache: bool = True
    include_graph: bool = True
    force_fail: bool = False
    force_hang: bool = False


class SlangReq(BaseModel):
    query: str
    use_cache: bool = True


@router.get("/meta")
def meta():
    return META


@router.post("/slang")
def slang(req: SlangReq):
    clean, injections = strip_injection(req.query)
    return {"rewrite": rewrite_sync(req.query, use_cache=req.use_cache),
            "injection_fragments": injections, "query_after_strip": clean,
            "slang_map_size": 8, "config_version": REWRITE_VERSION}


@router.post("/retrieve")
def retrieve_api(req: QueryReq):
    return retrieve(req.query, use_cache=req.use_cache, include_graph=req.include_graph,
                    force_rerank_fail=req.force_fail, force_rerank_hang=req.force_hang)


@router.post("/rerank")
def rerank_api(req: QueryReq):
    """演示 Reranker 成功/超时/失败降级：reranker_status=ok|fallback。"""
    idx = _idx()
    rerw = rewrite_sync(req.query, use_cache=req.use_cache)["query"]
    fused = idx.dense(rerw, 20), idx.bm25_search(rerw, 20)
    from common.retrieval import rrf
    merged = rrf(list(fused), k=60)
    rr = _run(rerank_async(
        rerw, merged, force_fail=req.force_fail, hang=req.force_hang))
    return {"query": rerw, "reranker_status": rr["status"], "attempts": rr["attempts"],
            "reason": rr.get("reason", ""), "timeout_s": RERANK_TIMEOUT,
            "top3": [{"chunk_id": c.chunk_id, "section": c.section,
                      "score": s} for c, s in rr["ranked"][:3]]}


@router.post("/graph")
def graph_api(req: QueryReq):
    rq = rewrite_sync(req.query, use_cache=req.use_cache)["query"]
    return get_engine().query(rq)


def _sync(fn):
    """把含 asyncio.run 的同步评测函数丢线程池，兼容 uvicorn 事件循环。"""
    return _run(asyncio.to_thread(fn))


@router.get("/eval")
def eval_api():
    if "eval" not in _CACHE:
        _CACHE["eval"] = _sync(evaluate)
    r = _CACHE["eval"]
    return {k: v for k, v in r.items() if k != "records"} | {"records_sample": r["records"][:5]}


@router.get("/analysis")
def analysis_api():
    if "analysis" not in _CACHE:
        _CACHE["analysis"] = _sync(analysis)
    return _CACHE["analysis"]


def chat_turn(query: str, session_id: str = "default") -> dict:
    """统一问答入口：确定性摘要（不依赖 LLM），附 trace、Top3、图谱路径与降级标记。"""
    tracer = Tracer()
    t0 = time.time()
    with tracer.span("slang_rewrite"):
        rw = rewrite_sync(query)
    with tracer.span("retrieve"):
        r = retrieve(query)
    top = r["top3"]
    safety = any(k in query for k in ("安全", "停电", "验电", "放电", "挂牌", "上锁", "应急", "带电"))
    parts = []
    if safety:
        parts.append("安全首步：停电→验电→放电→挂接地线→挂牌上锁（LOTO，来源：制度文件/电气安全红线十条.md 第3条）")
    for i, t in enumerate(top, 1):
        parts.append(f"{i}. {t['doc']}#{t['section']}：{t['text'][:150]}")
    answer = "；".join(parts) if parts else "未召回有效证据，建议转人工。"
    with tracer.span("assemble"):
        trace = tracer.result(module="wo03-2", session_id=session_id,
                              strategy="slang+dual+RRF+rerank+graph",
                              reranker_status=r["reranker_status"],
                              config_version=r["config_version"],
                              latency_ms=r["latency"], token=r["token"])
    return {
        "answer": answer,
        "trace": trace,
        "data": {"query_rewritten": r["query_rewritten"], "top3": top,
                 "graph_matches": r["graph"]["matches"],
                 "reranker_status": r["reranker_status"],
                 "data_status": r["data_status"],
                 "note": "ERR04/KM1/QF2/BF红灯为母胎设定MOCK，教学库出现次数为0"},
    }
