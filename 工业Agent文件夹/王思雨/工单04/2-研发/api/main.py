"""工业设备故障智能诊断 Agent —— 业务后端 API（工单04 任务2/3）。

FastAPI 服务，统一暴露：
  - POST /diagnose         端到端诊断 Agent（含全链路 trace）
  - POST /retrieve         混合检索（可指定 baseline / hybrid 配置）
  - POST /workorder        从诊断创建工单
  - GET  /workorder/{id}   工单详情
  - POST /workorder/{id}/advance   推进工单状态（完工归档触发知识沉淀数据飞轮）
  - GET  /trace/{session_id}       全链路 trace 查询（工单05）
  - GET  /traces                  最近 trace 列表
  - GET  /badcases                badcase 池（工单02/05）
  - GET  /eval/gate               质量门禁结果（工单05，CI 阻断用）
  - GET  /health                  健康检查

运行：
  set PYTHONPATH=src
  uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
无 DEEPSEEK_API_KEY 时自动用确定性 Mock LLM（MOCK_LLM=false 也会降级并告警）。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 保证无论从哪个 cwd 启动都能 import 到项目 src（pip install -e . 不可用时的兜底）
_SRC = str(Path(__file__).resolve().parents[2] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import time  # noqa: E402

from fastapi import FastAPI, HTTPException, Query  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from industrial_diag.agent.graph import run_diagnostic_agent  # noqa: E402
from industrial_diag.agent.tools.erp import query_spare_stock  # noqa: E402
from industrial_diag.config import settings  # noqa: E402
from industrial_diag.eval.eval_gate import run_gate  # noqa: E402
from industrial_diag.monitor.trace import get_trace_store  # noqa: E402
from industrial_diag.retrieval.hybrid import HybridRetriever  # noqa: E402
from industrial_diag.workorder import service as wo_service  # noqa: E402

app = FastAPI(
    title="工业设备故障智能诊断与工单管理 Agent",
    version=settings.project.get("version", "1.0.0"),
    description="私有化部署业务后端：混合检索 + 知识图谱 + 诊断 Agent + 智能工单 + 全链路监控",
)

# 单例检索器（BGE 加载慢，跨请求复用）
_hybrid: HybridRetriever | None = None
_baseline: HybridRetriever | None = None


def _get_retriever(config: str = "hybrid") -> HybridRetriever:
    global _hybrid, _baseline
    if config == "baseline":
        if _baseline is None:
            _baseline = HybridRetriever("baseline")
        return _baseline
    if _hybrid is None:
        _hybrid = HybridRetriever("hybrid")
    return _hybrid


# ============ 请求模型 ============
class DiagnoseReq(BaseModel):
    query: str = Field(..., description="故障描述（自然语言 / 故障码 / 黑话）")
    session_id: str | None = None


class RetrieveReq(BaseModel):
    query: str
    config: str = Field("hybrid", description="baseline | hybrid")
    top_k: int = 3


class WorkorderCreateReq(BaseModel):
    query: str
    diagnosis: dict | None = None
    erp_stock: dict | None = None
    scada: dict | None = None
    needs_human: bool = False
    high_risk: bool = False


class WorkorderAdvanceReq(BaseModel):
    to_status: str = Field(..., description="目标状态：dispatched/accepted/in_progress/completed/verified/archived")
    by: str = "system"
    note: str = ""
    # 完工归档时触发数据飞轮
    actual_root_cause: str | None = None
    actual_measure: str | None = None
    outcome: str = "resolved"


# ============ 端点 ============
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "industrial-fault-diag-agent",
        "version": settings.project.get("version"),
        "llm_provider": settings.llm.get("provider"),
        "llm_model": settings.deepseek_model,
        "mock_llm": settings.mock_llm,
        "kb_collection": settings.vector_store.get("collection"),
        "ts": time.time(),
    }


@app.post("/diagnose")
def diagnose(req: DiagnoseReq):
    """端到端诊断 Agent：返回 trace、6 要素诊断、置信度门、工单草稿、派工结果。"""
    t0 = time.perf_counter()
    result = run_diagnostic_agent(req.query, session_id=req.session_id)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    trace = result.get("trace", [])
    return {
        "session_id": result.get("session_id"),
        "query": req.query,
        "intent": result.get("intent"),
        "confidence": result.get("confidence"),
        "needs_human": result.get("needs_human"),
        "safety_check": result.get("safety_check"),
        "diagnosis": result.get("diagnosis"),
        "workorder": result.get("workorder_draft"),
        "dispatch": result.get("dispatch_result"),
        "trace_nodes": len(trace),
        "trace": trace,
        "elapsed_ms": elapsed_ms,
    }


@app.post("/retrieve")
def retrieve(req: RetrieveReq):
    r = _get_retriever(req.config)
    res = r.retrieve_sync(req.query, top_k=req.top_k)
    return {
        "query": req.query,
        "config": req.config,
        "rewritten_query": res.rewritten_query,
        "cache_hit": getattr(res, "cache_hit", False),
        "estimated_tokens": getattr(res, "estimated_tokens", 0),
        "estimated_cost": getattr(res, "estimated_cost", 0.0),
        "evidence": [
            {
                "source_file": e.get("source_file"),
                "section": e.get("section"),
                "score": e.get("score"),
                "fault_codes": e.get("fault_codes", []),
                "text": (e.get("text") or "")[:600],
            }
            for e in (res.evidence or [])[: req.top_k]
        ],
    }


@app.post("/workorder")
def create_workorder(req: WorkorderCreateReq):
    wo = wo_service.create_from_diagnosis(
        req.query, req.diagnosis, req.erp_stock, req.scada,
        needs_human=req.needs_human, high_risk=req.high_risk,
    )
    return wo.to_dict()


@app.get("/workorder/{workorder_id}")
def get_workorder(workorder_id: str):
    wo = wo_service.get(workorder_id)
    if not wo:
        raise HTTPException(status_code=404, detail=f"工单不存在: {workorder_id}")
    return wo.to_dict()


@app.post("/workorder/{workorder_id}/advance")
def advance_workorder(workorder_id: str, req: WorkorderAdvanceReq):
    ok, reason, wo = wo_service.advance_status(
        workorder_id, req.to_status, by=req.by, note=req.note,
    )
    if not ok or wo is None:
        raise HTTPException(status_code=400, detail=reason)
    out = wo.to_dict()
    # 完工归档 → 数据飞轮：真实处置沉淀回知识库
    if req.to_status in ("archived", "completed"):
        case_id = wo_service.sediment_knowledge(
            wo, actual_root_cause=req.actual_root_cause,
            actual_measure=req.actual_measure, outcome=req.outcome,
        )
        out["knowledge_sediment_id"] = case_id
    out["advance_reason"] = reason
    return out


@app.get("/trace/{session_id}")
def get_trace(session_id: str):
    ts = get_trace_store()
    trace = ts.get(session_id)
    if not trace:
        raise HTTPException(status_code=404, detail=f"trace 不存在: {session_id}")
    return {
        "session_id": session_id,
        "trace": trace.get("trace", []),
        "node_latency_stats": ts.node_latency_stats(session_id),
        "slow_nodes": ts.slow_nodes(session_id),
    }


@app.get("/traces")
def list_traces(limit: int = Query(20, ge=1, le=200)):
    ts = get_trace_store()
    docs = ts.recent(limit)
    return {
        "total": len(docs),
        "traces": [
            {
                "session_id": d.get("session_id"),
                "query": d.get("query"),
                "nodes": len(d.get("trace", [])),
                "confidence": d.get("confidence"),
                "needs_human": d.get("needs_human"),
                "ts": d.get("ts") or d.get("_ts"),
            }
            for d in docs
        ],
    }


@app.get("/badcases")
def list_badcases(limit: int = Query(50, ge=1, le=500), config: str = "baseline"):
    """读取 badcase 池（工单02 三大缺陷 / 工单05 治理）。"""
    import json as _json
    from pathlib import Path as _P
    p = _P(settings.kb_dir) / f"badcases_{config}.jsonl"
    if not p.exists():
        return {"config": config, "total": 0, "badcases": []}
    rows = [_json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {"config": config, "total": len(rows), "badcases": rows[:limit]}


@app.get("/eval/gate")
def eval_gate():
    """质量门禁（工单05）：供 CI/CD 阻断 PR 合并 / Tag 发布。"""
    return run_gate()


@app.get("/spare/{part_no}")
def spare(part_no: str, warehouse: str | None = None):
    """备件库存查询（工单04 多端应用·备件查询）。"""
    return query_spare_stock(part_no, warehouse)


# ============ 多端前端（工单04 任务4：PC / PAD / 手机自适应） ============
_STATIC = Path(__file__).resolve().parents[1] / "static"


@app.get("/")
def index():
    return RedirectResponse("/app/")


if _STATIC.exists():
    app.mount("/app", StaticFiles(directory=str(_STATIC), html=True), name="webapp")

# ============ 各工单独立前端（每个工单文件夹内的 frontend 页面） ============
def _find_project_root() -> Path:
    """向上查找包含“工单01”的目录，即为项目根（兼容 runtime 迁移后的目录层级）。"""
    for p in Path(__file__).resolve().parents:
        if (p / "工单01").exists():
            return p
    return Path(__file__).resolve().parents[5]


_ROOT = _find_project_root()
_WO_PAGES = {
    "wo01": "工单01", "wo02": "工单02", "wo030": "工单03-0", "wo031": "工单03-1",
    "wo032": "工单03-2", "wo033": "工单03-3", "wo034": "工单03-4", "wo04": "工单04", "wo05": "工单05",
}
for _alias, _dir in _WO_PAGES.items():
    _page = _ROOT / _dir / "2-研发" / "frontend"
    if _page.exists():
        app.mount(f"/{_alias}", StaticFiles(directory=str(_page), html=True), name=f"page_{_alias}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("apps.api.main:app", host="0.0.0.0", port=8000, reload=False)
