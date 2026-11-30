"""工单7（03-4）—— 工单闭环 API（FastAPI）。

承接诊断 → 生成工单 → ERP 校验 → 派工推荐 → 审批/状态流转 → MCP 工具。
启动：uvicorn api_workorder:app --port 8007
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
WO6 = ROOT / "工单6_故障诊断Agent" / "研发" / "src"
for p in (str(ROOT), str(SRC), str(WO6)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI                    # noqa: E402
from pydantic import BaseModel, Field          # noqa: E402
from diagnosis_agent import DiagnosisAgent     # noqa: E402
from workorder_service import WorkOrderService  # noqa: E402
from mcp_registry import build_default_registry  # noqa: E402

app = FastAPI(title="工业智能工单闭环 API", version="1.0.0")
_agent: Optional[DiagnosisAgent] = None
_svc = WorkOrderService()
_mcp = build_default_registry(_svc.erp)


class DiagnoseWORequest(BaseModel):
    query: str
    site_id: str = "East_China"
    idempotency_key: Optional[str] = None
    approved: bool = False


class ApproveRequest(BaseModel):
    operator: str = "维修主管"


class TransitionRequest(BaseModel):
    to_status: str
    operator: str = "维修主管"


class MCPCallRequest(BaseModel):
    name: str
    args: dict = Field(default_factory=dict)
    approved: bool = False


def get_agent() -> DiagnosisAgent:
    global _agent
    if _agent is None:
        _agent = DiagnosisAgent()
    return _agent


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/workorder/from-diagnosis")
async def from_diagnosis(req: DiagnoseWORequest) -> dict:
    """一条龙：诊断 → 工单（ERP 校验 + 派工推荐）。"""
    diagnosis = await get_agent().run_async(req.query, session_id="WO-API")
    return await _svc.process(diagnosis, req.site_id, req.idempotency_key, req.approved)


@app.get("/api/workorder/{workorder_id}")
def get_workorder(workorder_id: str) -> dict:
    return _svc.get(workorder_id) or {"error": "工单不存在"}


@app.post("/api/workorder/{workorder_id}/approve")
def approve(workorder_id: str, req: ApproveRequest) -> dict:
    return _svc.approve(workorder_id, req.operator)


@app.post("/api/workorder/{workorder_id}/transition")
def transition(workorder_id: str, req: TransitionRequest) -> dict:
    return _svc.transition(workorder_id, req.to_status, req.operator)


@app.get("/api/mcp/tools")
def mcp_tools() -> dict:
    return {"tools": _mcp.list_tools()}


@app.post("/api/mcp/call")
def mcp_call(req: MCPCallRequest) -> dict:
    return _mcp.call(req.name, req.args, req.approved)
