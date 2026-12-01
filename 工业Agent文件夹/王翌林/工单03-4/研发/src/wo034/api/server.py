# -*- coding: utf-8 -*-
"""工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP。

统一响应：{"code": 0, "message": "ok", "data": {...}}；业务异常映射结构化错误码。
"""
from __future__ import annotations

from typing import Dict, Optional

from fastapi import Body, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..common.config import CONFIG
from ..common.errors import WoError, fail, ok
from ..common.rbac import Actor
from ..common.utils import json_read
from ..orchestrator.closed_loop import ClosedLoop
from ..orchestrator.runtime import Runtime

app = FastAPI(title="工业智能工单 Agent（ERP/EAM 业务闭环）", version="1.0.0")
app.state.runtime: Optional[Runtime] = None


class CreateWorkOrderRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    diagnosis: Dict = Field(..., description="03-3 六字段诊断 JSON")
    site_id: str = "华东"
    actor: Dict = Field(default_factory=lambda: {"user_id": "S-9001",
                                                 "name": "维修主管", "role": "supervisor",
                                                 "site": "华东"})


class ActorRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    actor: Dict = Field(default_factory=dict)


class DispatchRecommendRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    actor: Dict = Field(default_factory=dict)


class DispatchApproveRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    approval_id: str
    technician_id: str = ""
    comment: str = ""
    actor: Dict = Field(default_factory=dict)


class FeedbackRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    feedback: Dict
    actor: Dict = Field(default_factory=dict)


class ReviewRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    action: str = Field(..., pattern="^(?i)(PASS|RETURN|SUPPLEMENT|REJECT)$")
    comment: str = ""
    actor: Dict = Field(default_factory=dict)


class ModifyRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    changes: Dict
    comment: str = ""
    actor: Dict = Field(default_factory=dict)


class KnowledgeRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    actor: Dict = Field(default_factory=dict)
    commit_sha: str = ""


class RollbackRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    target_version: Optional[str] = None


class DemoRequest(BaseModel):
    """工单03-4 HTTP 服务：智能工单 / ERP / EAM / 反馈审核 / 知识沉淀 / MCP；集中维护该职责的数据与行为。"""
    scenario: str = Field("success", pattern="^(success|shortage)$")


def _rt(request: Request) -> Runtime:
    runtime = request.app.state.runtime
    if runtime is None:
        runtime = Runtime()
        request.app.state.runtime = runtime
    return runtime


def _actor(data: Dict) -> Actor:
    return Actor(**{k: v for k, v in (data or {}).items()
                    if k in ("user_id", "name", "role", "site", "certificates",
                             "all_sites")})


@app.exception_handler(WoError)
async def _wo_error_handler(_: Request, exc: WoError) -> JSONResponse:
    return JSONResponse(status_code=exc.http_status, content=fail(exc))


@app.get("/health")
async def health(request: Request) -> dict:
    rt = _rt(request)
    return ok({"status": "up", "service": "wo034-workorder-agent",
               "api_port": CONFIG.API_PORT, "storage": rt.store.meta(),
               "workorders": rt.store.mysql.stats()["workorders"],
               "tools": len(rt.registry.contracts)})


@app.get("/api/v1/metrics")
async def metrics(request: Request) -> dict:
    return ok(_rt(request).snapshot())


@app.get("/api/v1/workorders")
async def list_workorders(request: Request, status: str = "", site_id: str = "",
                          limit: int = Query(50, ge=1, le=200)) -> dict:
    return ok(_rt(request).workorders.list(status=status, site_id=site_id, limit=limit))


@app.post("/api/v1/workorders")
async def create_workorder(request: Request, req: CreateWorkOrderRequest) -> dict:
    rt = _rt(request)
    result = rt.workorders.create_from_diagnosis(req.diagnosis, _actor(req.actor),
                                                 site_id=req.site_id)
    return ok({"workorder": result["workorder"],
               "idempotent_replay": result["idempotent_replay"],
               "requires_senior_review": result.get("requires_senior_review", False)})


@app.post("/api/v1/workorders/preview")
async def preview_workorder(request: Request, req: CreateWorkOrderRequest) -> dict:
    return ok(_rt(request).workorders.preview(req.diagnosis, req.site_id))


@app.get("/api/v1/workorders/{workorder_id}")
async def get_workorder(request: Request, workorder_id: str) -> dict:
    return ok(_rt(request).workorders.get(workorder_id))


@app.post("/api/v1/workorders/{workorder_id}/modify")
async def modify_workorder(request: Request, workorder_id: str,
                           req: ModifyRequest) -> dict:
    return ok(_rt(request).workorders.modify(workorder_id, req.changes,
                                             _actor(req.actor), req.comment))


@app.post("/api/v1/workorders/{workorder_id}/cancel")
async def cancel_workorder(request: Request, workorder_id: str,
                           req: ActorRequest) -> dict:
    return ok(_rt(request).workorders.cancel(workorder_id, _actor(req.actor)))


@app.post("/api/v1/workorders/{workorder_id}/dispatch/recommend")
async def recommend_dispatch(request: Request, workorder_id: str,
                             req: DispatchRecommendRequest) -> dict:
    return ok(_rt(request).dispatch.recommend(workorder_id, _actor(req.actor)))


@app.post("/api/v1/workorders/{workorder_id}/dispatch/approve")
async def approve_dispatch(request: Request, workorder_id: str,
                           req: DispatchApproveRequest) -> dict:
    rt = _rt(request)
    result = rt.dispatch.approve_and_dispatch(
        workorder_id, req.approval_id, _actor(req.actor), req.technician_id, req.comment)
    return ok({k: v for k, v in result.items() if k != "token"})


@app.post("/api/v1/workorders/{workorder_id}/dispatch/reject")
async def reject_dispatch(request: Request, workorder_id: str,
                          req: DispatchApproveRequest) -> dict:
    return ok(_rt(request).dispatch.reject_dispatch(
        workorder_id, req.approval_id, _actor(req.actor), req.comment))


@app.post("/api/v1/workorders/{workorder_id}/start")
async def start_repair(request: Request, workorder_id: str, req: ActorRequest) -> dict:
    return ok(_rt(request).workorders.start_repair(workorder_id, _actor(req.actor)))


@app.post("/api/v1/workorders/{workorder_id}/feedback")
async def submit_feedback(request: Request, workorder_id: str,
                          req: FeedbackRequest) -> dict:
    return ok(_rt(request).feedback.submit(workorder_id, req.feedback,
                                           _actor(req.actor)))


@app.post("/api/v1/workorders/{workorder_id}/review")
async def review_feedback(request: Request, workorder_id: str,
                          req: ReviewRequest) -> dict:
    return ok(_rt(request).feedback.review(workorder_id, req.action,
                                           _actor(req.actor), req.comment))


@app.post("/api/v1/workorders/{workorder_id}/knowledge/ingest")
async def knowledge_ingest(request: Request, workorder_id: str,
                           req: KnowledgeRequest) -> dict:
    return ok(_rt(request).knowledge.ingest(workorder_id, _actor(req.actor),
                                            req.commit_sha))


@app.get("/api/v1/spares/query")
async def query_spares(request: Request, part_no: str, site_id: str = "华东",
                       quantity: int = Query(1, ge=1)) -> dict:
    rt = _rt(request)
    result = await rt.erp_tool.query_spare_inventory(part_no, site_id, quantity)
    return ok(result)


@app.post("/api/v1/eam/v1/workorder/create_and_dispatch")
async def eam_create_and_dispatch(request: Request,
                                  payload: Dict = Body(...)) -> dict:
    """EAM 入站接口（必须带主管审批令牌）。"""
    rt = _rt(request)
    actor = _actor(payload.get("actor") or {"user_id": "S-9001", "role": "supervisor",
                                            "site": "华东"})
    token = payload.get("approval_token", "")
    arguments = {"workorder_id": payload.get("workorder_id"),
                 "technician_id": payload.get("technician_id", ""),
                 "approval_id": payload.get("approval_id", ""),
                 "approval_token": token}
    outcome = await rt.registry.call("eam.create_and_dispatch", arguments, actor,
                                     approval_token=token,
                                     discovered_by="eam.webhook")
    return ok(outcome)


@app.get("/api/v1/approvals")
async def list_approvals(request: Request) -> dict:
    rt = _rt(request)
    pending = rt.approvals.pending()
    return ok({"pending": pending, "count": len(pending)})


@app.get("/api/v1/knowledge/versions")
async def knowledge_versions(request: Request) -> dict:
    rt = _rt(request)
    return ok({"current": rt.knowledge.current_version(),
               "versions": rt.knowledge.versions(),
               "exceptions": rt.knowledge.exceptions()})


@app.post("/api/v1/knowledge/rollback")
async def knowledge_rollback(request: Request, req: RollbackRequest) -> dict:
    return ok(_rt(request).knowledge.rollback(req.target_version))


@app.get("/api/v1/tools")
async def list_tools(request: Request) -> dict:
    return ok({"tools": _rt(request).registry.list_tools(),
               "stats": _rt(request).registry.stats()})


@app.post("/api/v1/mcp")
async def mcp_endpoint(request: Request, payload: Dict = Body(...)) -> dict:
    from ..mcp.server import MCPServer

    server = MCPServer(_rt(request).registry)
    return await server.handle(payload)


@app.post("/api/v1/demo/closed-loop")
async def demo_closed_loop(request: Request, req: DemoRequest) -> dict:
    rt = _rt(request)
    path = CONFIG.DIAGNOSIS_SAMPLE if req.scenario == "shortage" else (
        CONFIG.CONFIG_DIR / "mock" / "diagnosis_g120.json")
    diagnosis = json_read(path, default={}) or {}
    result = await ClosedLoop(rt).run_async(diagnosis, site_id="华东")
    return ok(result)
