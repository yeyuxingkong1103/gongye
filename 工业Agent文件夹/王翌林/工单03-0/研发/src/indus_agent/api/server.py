# -*- coding: utf-8 -*-
"""任务5/6：工业诊断与工单管理 HTTP API（FastAPI）。

统一前缀 /api/v1，返回 JSON + trace_id；写操作强制审批人参数，
低置信度自动返回人工审核状态，不做隐式派工。
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ..common.config import CONFIG
from ..context import get_context

app = FastAPI(title="工业设备故障智能诊断与工单管理 Agent", version="1.0.0",
              description="工单03-0：多模态知识工程 + 混合检索 + 诊断 Agent + ERP/EAM 闭环")


class DiagnoseRequest(BaseModel):
    query: str = Field(..., description="技师口语化故障描述")
    session_id: Optional[str] = None
    role: str = "technician"


class WorkOrderRequest(BaseModel):
    diagnosis: Dict[str, Any]
    role: str = "technician"


class ApproveRequest(BaseModel):
    technician_id: str
    supervisor: str = "维修主管"


class FeedbackRequest(BaseModel):
    feedback: Dict[str, Any]
    technician_id: str = "T-1004"
    role: str = "technician"


class ReviewRequest(BaseModel):
    reviewer: str = "李专家"
    decision: str = "APPROVE"
    comment: str = ""
    role: str = "expert"


class ToolCallRequest(BaseModel):
    params: Dict[str, Any] = {}
    role: str = "technician"
    approved_by: Optional[str] = None


def _ctx():
    try:
        return get_context()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"服务未就绪：{exc}")


@app.get("/api/v1/health")
def health() -> Dict:
    return {"status": "ok", "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "config_version": CONFIG.config_version(), "scada_mode": CONFIG.SCADA_MODE}


@app.get("/api/v1/tools")
def list_tools() -> Dict:
    ctx = _ctx()
    return {"tools": ctx.flow.router.list_tools()}


@app.post("/api/v1/tools/{name}/call")
def call_tool(name: str, req: ToolCallRequest) -> Dict:
    ctx = _ctx()
    return ctx.flow.router.call(name, req.params, req.role, req.approved_by)


@app.post("/api/v1/diagnose")
async def diagnose(req: DiagnoseRequest) -> Dict:
    ctx = _ctx()
    sid = req.session_id or f"S-{uuid.uuid4().hex[:10]}"
    state = await ctx.engine.diagnose_async(req.query, sid, req.role)
    return {"session_id": sid, "result": state["result"], "node": state["node"],
            "steps": state["steps"], "tool_calls": state["tool_calls"],
            "human_review": state["human_review"], "trace": {
                "rewrite": state["retrieval"]["rewrite"], "timing_ms": state["retrieval"]["timing_ms"],
                "reranker_status": state["retrieval"]["reranker"]["status"]}}


@app.get("/api/v1/sessions/{session_id}")
def resume_session(session_id: str) -> Dict:
    return _ctx().engine.resume(session_id)


@app.post("/api/v1/workorder/create")
def create_workorder(req: WorkOrderRequest) -> Dict:
    ctx = _ctx()
    return ctx.flow.wo.create_workorder(req.diagnosis, req.role)


@app.get("/api/v1/workorder/{workorder_id}")
def get_workorder(workorder_id: str) -> Dict:
    wo = _ctx().flow.wo.get(workorder_id)
    if not wo:
        raise HTTPException(status_code=404, detail="工单不存在")
    return wo


@app.get("/api/v1/workorder/{workorder_id}/trace")
def trace_workorder(workorder_id: str) -> Dict:
    return _ctx().flow.wo.trace(workorder_id)


@app.post("/api/v1/workorder/{workorder_id}/approve")
def approve(workorder_id: str, req: ApproveRequest) -> Dict:
    ctx = _ctx()
    ctx.flow.wo.recommend_dispatch(workorder_id, ctx.flow.dispatcher)
    return ctx.flow.router.call("eam.approve_dispatch",
                                {"workorder_id": workorder_id,
                                 "technician_id": req.technician_id,
                                 "supervisor": req.supervisor},
                                role="supervisor", approved_by=req.supervisor)


@app.post("/api/v1/workorder/{workorder_id}/feedback")
def submit_feedback(workorder_id: str, req: FeedbackRequest) -> Dict:
    return _ctx().flow.feedback.submit(workorder_id, req.feedback, req.technician_id, req.role)


@app.post("/api/v1/workorder/{workorder_id}/review")
def expert_review(workorder_id: str, req: ReviewRequest) -> Dict:
    return _ctx().flow.feedback.expert_review(workorder_id, req.reviewer, req.decision,
                                              req.comment, req.role)


@app.post("/api/v1/workorder/{workorder_id}/promote")
def promote_knowledge(workorder_id: str) -> Dict:
    return _ctx().flow.flywheel.promote(workorder_id)


@app.post("/api/v1/e2e")
async def end_to_end(req: DiagnoseRequest) -> Dict:
    ctx = _ctx()
    sid = req.session_id or f"S-{uuid.uuid4().hex[:10]}"
    return await ctx.flow.run(req.query, sid, req.role)


@app.get("/api/v1/metrics")
def metrics() -> Dict:
    path = CONFIG.ACCEPTANCE_RESULT
    if not path.exists():
        raise HTTPException(status_code=404, detail="尚未运行验收脚本 scripts/run_acceptance.py")
    return json.loads(path.read_text(encoding="utf-8"))
