# -*- coding: utf-8 -*-
"""
FastAPI 接口层
---------------
对外提供诊断、RAG 检索、知识库、工单、MCP、监控、评测七组接口，
统一响应结构与错误码；所有写操作均经过权限/审批校验。
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agent.diagnosis_agent import DiagnosisAgent, SupervisorAgent
from app.core.config import get_settings
from app.core.llm_client import get_llm
from app.core.storage import JsonLite
from app.integrations.eam import EamClient
from app.integrations.erp import ErpClient
from app.integrations.scada import ScadaClient
from app.knowledge.knowledge_base import KnowledgeBase
from app.monitor.badcase import BadcaseManager
from app.monitor.evaluator import EvaluationRunner
from app.monitor.trace import get_trace_store
from app.retrieval.hybrid import HybridRetrievalEngine
from app.workorder.mcp import McpToolServer
from app.workorder.service import WorkOrderService

router = APIRouter(prefix="/api")
settings = get_settings()
trace_store = get_trace_store()
badcase_manager = BadcaseManager()
mcp_server = McpToolServer()

_AGENT: Optional[DiagnosisAgent] = None
_SUPERVISOR: Optional[SupervisorAgent] = None
_KB: Optional[KnowledgeBase] = None
_WO: Optional[WorkOrderService] = None
_ENGINE: Optional[HybridRetrievalEngine] = None


# ---------------------------------------------------------------------------
# 惰性单例
# ---------------------------------------------------------------------------
def kb() -> KnowledgeBase:
    global _KB
    if _KB is None:
        _KB = KnowledgeBase.get()
        _KB.ensure_ready()
    return _KB


def agent() -> DiagnosisAgent:
    global _AGENT
    if _AGENT is None:
        _AGENT = DiagnosisAgent()
    return _AGENT


def supervisor() -> SupervisorAgent:
    global _SUPERVISOR
    if _SUPERVISOR is None:
        _SUPERVISOR = SupervisorAgent()
    return _SUPERVISOR


def workorder_service() -> WorkOrderService:
    global _WO
    if _WO is None:
        _WO = WorkOrderService()
    return _WO


def engine() -> HybridRetrievalEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = HybridRetrievalEngine(kb())
    return _ENGINE


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------
class DiagnosisRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    device_id: str = "EQ-PORT-CRANE-03"
    site_id: Optional[str] = None
    mode: str = "single"


class RetrievalRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    strategy: str = "parent_child"
    top_k: int = 3


class WorkOrderGenerateRequest(BaseModel):
    diagnosis: Dict[str, Any]
    site_id: Optional[str] = None


class ApproveRequest(BaseModel):
    approver: str = "王主管"
    role: str = "维修主管"
    assignee: Optional[str] = None


class FeedbackRequest(BaseModel):
    feedback: Dict[str, Any]
    operator: str = "张建国"


class ReviewRequest(BaseModel):
    reviewer: str = "刘专家"
    role: str = "专家"
    decision: str = "通过"
    comment: str = ""


class StatusRequest(BaseModel):
    to_status: str
    operator: str = "系统"
    role: str = "维修主管"
    reason: str = ""


class McpCallRequest(BaseModel):
    tool: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    approval_token: Optional[str] = None
    operator: str = "agent"


class BadcaseUpdateRequest(BaseModel):
    status: str
    analysis: str = ""
    fix_commit: str = ""
    owner: str = "quality-agent"


class RebuildRequest(BaseModel):
    force: bool = True


# ---------------------------------------------------------------------------
# 基础 / 驾驶舱
# ---------------------------------------------------------------------------
@router.get("/health")
async def health() -> Dict[str, Any]:
    return {
        "status": "ok", "app": settings.app_name, "version": settings.app_version,
        "commit_sha": settings.commit_sha,
        "llm": get_llm().health(), "scada": ScadaClient().health(),
        "erp": ErpClient().health(), "eam": EamClient().health(),
        "knowledge_ready": kb().ready, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


@router.get("/config")
async def config() -> Dict[str, Any]:
    return settings.as_public_dict()


@router.get("/dashboard")
async def dashboard() -> Dict[str, Any]:
    kb_stats = kb().stats()
    traces = trace_store.metrics()
    badcase = badcase_manager.analytics()
    workorders = workorder_service().list_workorders(limit=10)
    latest_eval = JsonLite.read(settings.eval_dir / "latest_report.json", {})
    return {
        "kpi": {
            "documents": kb_stats["documents"], "cases": kb_stats["cases"],
            "chunks": sum(v["count"] for v in kb_stats["chunk_stats"].values()
                          if isinstance(v, dict)),
            "graph_nodes": kb_stats["graph"]["node_count"],
            "requests": traces.get("requests", 0),
            "success_rate": traces.get("success_rate", 0),
            "p95_ms": traces.get("p95_ms", 0),
            "hit3": latest_eval.get("retrieval", {}).get("hybrid", {}).get("hit3"),
            "gate": latest_eval.get("gate", {}).get("result", "NOT_RUN"),
            "open_badcases": sum(v for k, v in badcase["by_status"].items() if k != "CLOSED"),
            "workorders": len(workorders),
        },
        "knowledge": kb_stats,
        "traces": traces,
        "badcase": badcase,
        "recent_workorders": workorders[:5],
        "retrieval_stats": engine().stats(),
        "llm_cost": get_llm().cost_report(),
        "eval": {"run_id": latest_eval.get("run_id"), "gate": latest_eval.get("gate", {}),
                 "rag": latest_eval.get("rag", {}), "created_at": latest_eval.get("created_at")},
        "system": settings.as_public_dict(),
        "health": {"scada": ScadaClient().health(), "erp": ErpClient().health(),
                    "eam": EamClient().health()},
    }


# ---------------------------------------------------------------------------
# 诊断
# ---------------------------------------------------------------------------
@router.post("/diagnosis")
async def diagnose(req: DiagnosisRequest) -> Dict[str, Any]:
    if req.mode == "multi":
        result = await supervisor().run(req.query, req.device_id, req.site_id)
        diagnosis = result.get("diagnosis", {})
        if diagnosis:
            badcase_manager.detect_from_trace(
                trace_store.get_trace(diagnosis.get("trace_id", "")) or {}, diagnosis)
        return result
    result = await agent().run(req.query, req.device_id, req.site_id)
    if result.get("status") == "FAILED":
        raise HTTPException(status_code=500, detail=result)
    trace = trace_store.get_trace(result.get("trace_id", "")) or {}
    created = badcase_manager.detect_from_trace(trace, result)
    result["badcases_created"] = [b.badcase_id for b in created]
    return result


@router.get("/diagnosis/{session_id}/checkpoint")
async def checkpoint(session_id: str) -> Dict[str, Any]:
    return agent().resume_demo(session_id)


@router.get("/diagnosis/memory/{device_id}")
async def memory(device_id: str) -> Dict[str, Any]:
    return {"device_id": device_id, "memories": agent().recall_memory(device_id)}


# ---------------------------------------------------------------------------
# 检索
# ---------------------------------------------------------------------------
@router.post("/retrieval/search")
async def retrieval_search(req: RetrievalRequest) -> Dict[str, Any]:
    return await engine().retrieve(req.query, strategy=req.strategy, top_k=req.top_k)


@router.get("/retrieval/stats")
async def retrieval_stats() -> Dict[str, Any]:
    return {"engine": engine().stats(), "kb": kb().stats(),
            "jargon": engine().rewriter.stats(), "mcp": mcp_server.tool_selection_benchmark()}


# ---------------------------------------------------------------------------
# 知识库
# ---------------------------------------------------------------------------
@router.get("/knowledge/stats")
async def knowledge_stats() -> Dict[str, Any]:
    return kb().stats()


@router.get("/knowledge/documents")
async def knowledge_documents() -> Dict[str, Any]:
    return {"total": len(kb().documents), "documents": kb().documents}


@router.get("/knowledge/cases")
async def knowledge_cases() -> Dict[str, Any]:
    return {"total": len(kb().cases), "cases": kb().cases}


@router.get("/knowledge/spares")
async def knowledge_spares() -> Dict[str, Any]:
    return {"total": len(kb().spares), "spares": kb().spares}


@router.get("/knowledge/safety")
async def knowledge_safety() -> Dict[str, Any]:
    return {"total": len(kb().safety_rules), "rules": kb().safety_rules,
            "inspections": kb().inspections}


@router.get("/knowledge/graph")
async def knowledge_graph(code: Optional[str] = None) -> Dict[str, Any]:
    if code:
        return {"code": code, "results": kb().graph.find_fault(code),
                "stats": kb().graph.stats()}
    stats = kb().graph.stats()
    nodes = list(kb().graph.nodes.values())
    return {"stats": stats, "nodes": nodes[:80], "edges": kb().graph.edges[:120]}


@router.get("/knowledge/review-queue")
async def review_queue() -> Dict[str, Any]:
    return {"items": kb().meta.get("review_queue", []),
            "count": len(kb().meta.get("review_queue", []))}


@router.post("/knowledge/rebuild")
async def rebuild(req: RebuildRequest) -> Dict[str, Any]:
    meta = kb().build(snapshot=req.force)
    global _ENGINE
    _ENGINE = None
    return {"success": True, "meta": {k: v for k, v in meta.items()
                                       if k in ("built_at", "build_elapsed_s", "asset_summary",
                                                "chunk_stats", "extraction_stats", "graph_stats")}}


# ---------------------------------------------------------------------------
# 工单
# ---------------------------------------------------------------------------
@router.post("/workorders/generate")
async def generate_workorder(req: WorkOrderGenerateRequest) -> Dict[str, Any]:
    result = await workorder_service().generate(req.diagnosis, site_id=req.site_id)
    if not result.get("success"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.get("/workorders")
async def list_workorders(limit: int = 50) -> Dict[str, Any]:
    items = workorder_service().list_workorders(limit)
    return {"total": len(items), "workorders": items}


@router.get("/workorders/{workorder_id}")
async def get_workorder(workorder_id: str) -> Dict[str, Any]:
    order = workorder_service().get_workorder(workorder_id)
    if not order:
        raise HTTPException(status_code=404, detail="工单不存在")
    return order


@router.post("/workorders/{workorder_id}/approve")
async def approve_workorder(workorder_id: str, req: ApproveRequest) -> Dict[str, Any]:
    result = await workorder_service().approve_and_dispatch(
        workorder_id, req.approver, req.role, req.assignee)
    if not result.get("success"):
        raise HTTPException(status_code=403, detail=result)
    return result


@router.post("/workorders/{workorder_id}/feedback")
async def submit_feedback(workorder_id: str, req: FeedbackRequest) -> Dict[str, Any]:
    result = workorder_service().submit_feedback(workorder_id, req.feedback, req.operator)
    if not result.get("success"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/workorders/{workorder_id}/review")
async def review_workorder(workorder_id: str, req: ReviewRequest) -> Dict[str, Any]:
    result = workorder_service().expert_review(
        workorder_id, req.reviewer, req.role, req.decision, req.comment)
    if not result.get("success"):
        raise HTTPException(status_code=403, detail=result)
    return result


@router.post("/workorders/{workorder_id}/status")
async def update_status(workorder_id: str, req: StatusRequest) -> Dict[str, Any]:
    result = workorder_service().update_status(
        workorder_id, req.to_status, req.operator, req.role, req.reason)
    if not result.get("success"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.get("/inventory")
async def inventory(part_no: str, site_id: str = "East_China") -> Dict[str, Any]:
    return await ErpClient().query_spare_inventory(part_no, site_id)


@router.get("/technicians")
async def technicians(site_id: Optional[str] = None,
                      required_certificate: str = "高压电工持证",
                      required_skill: str = "变频器") -> Dict[str, Any]:
    return EamClient().match_technicians(site_id or settings.site_default,
                                         required_certificate, required_skill)


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------
@router.get("/mcp/tools")
async def mcp_tools() -> Dict[str, Any]:
    return mcp_server.discover()


@router.post("/mcp/call")
async def mcp_call(req: McpCallRequest) -> Dict[str, Any]:
    result = await mcp_server.call(req.tool, req.arguments, req.approval_token, req.operator)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.get("/mcp/benchmark")
async def mcp_benchmark() -> Dict[str, Any]:
    return mcp_server.tool_selection_benchmark()


# ---------------------------------------------------------------------------
# 监控 / Badcase / 评测
# ---------------------------------------------------------------------------
@router.get("/traces")
async def traces(limit: int = 30, keyword: str = "") -> Dict[str, Any]:
    rows = trace_store.search(keyword, limit) if keyword else trace_store.list_traces(limit)
    return {"total": len(rows), "traces": rows, "metrics": trace_store.metrics()}


@router.get("/traces/{trace_id}")
async def trace_detail(trace_id: str) -> Dict[str, Any]:
    trace = trace_store.get_trace(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail="Trace 不存在")
    return trace


@router.get("/metrics")
async def metrics() -> Dict[str, Any]:
    return {"traces": trace_store.metrics(), "alerts": trace_store.alerts(30),
            "badcase": badcase_manager.analytics(), "llm_cost": get_llm().cost_report(),
            "retrieval": engine().stats()}


@router.get("/badcases")
async def badcases(status: Optional[str] = None, category: Optional[str] = None,
                   limit: int = 100) -> Dict[str, Any]:
    rows = badcase_manager.list(limit, status, category)
    return {"total": len(rows), "badcases": rows, "analytics": badcase_manager.analytics()}


@router.post("/badcases/{badcase_id}/update")
async def update_badcase(badcase_id: str, req: BadcaseUpdateRequest) -> Dict[str, Any]:
    result = badcase_manager.update(badcase_id, req.status, req.analysis,
                                    req.fix_commit, req.owner)
    if not result.get("success"):
        raise HTTPException(status_code=404, detail=result)
    return result


@router.get("/badcases/{trace_id}/analysis")
async def badcase_analysis(trace_id: str) -> Dict[str, Any]:
    return badcase_manager.trace_analysis(trace_id)


def _strip_eval_details(report: Dict[str, Any]) -> Dict[str, Any]:
    """裁剪评测报告中的明细数组，保留页面渲染所需结构与 chunk_comparison 列表。"""
    retrieval = {}
    for key, value in report.get("retrieval", {}).items():
        if isinstance(value, dict):
            retrieval[key] = {k: v for k, v in value.items() if k != "details"}
        else:
            retrieval[key] = value  # chunk_comparison 等列表型数据原样返回
    agent = {k: v for k, v in report.get("agent", {}).items() if k != "details"}
    return {k: v for k, v in report.items() if k not in ("retrieval", "agent")} | {
        "retrieval": retrieval, "agent": agent,
    }


@router.get("/eval/latest")
async def eval_latest() -> Dict[str, Any]:
    report = JsonLite.read(settings.eval_dir / "latest_report.json", {})
    if not report:
        raise HTTPException(status_code=404, detail="尚未运行评测")
    return _strip_eval_details(report)


@router.post("/eval/run")
async def eval_run(limit: Optional[int] = None) -> Dict[str, Any]:
    report = await EvaluationRunner().run(agent_limit=limit)
    return _strip_eval_details(report)
