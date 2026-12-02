"""工单03-4 API：智能工单生成、ERP/EAM 集成与业务闭环。

平台自动发现 META + router；chat_turn 供统一平台 /api/wo03-4/chat 调用。
sys.path 插入 delivery 根 + wo03-4/src 两路径（避免同名 src 包互相覆盖）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fastapi import APIRouter  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import eam  # noqa: E402
import erp  # noqa: E402
import flywheel  # noqa: E402
import mcp  # noqa: E402
import review  # noqa: E402
from schema import (FIELDS, LOTO_STEPS, STATES, safety_gate_report,  # noqa: E402
                    validate_diagnosis, workorder_schema)
from security import USERS, require_permission  # noqa: E402
from storage import alerts, get_workorder, state_logs  # noqa: E402
from workflow import (SAMPLES, analysis, build_diagnosis, chat_turn as _chat_turn,  # noqa: E402
                      create_workorder, run_case)

META = {
    "id": "wo03-4",
    "track": "intelligence",
    "title": "工单03-4 · 智能工单生成、ERP/EAM 集成与业务闭环",
    "work_order": "工单03-4：智能工单生成、ERP_EAM集成与业务闭环.pdf",
    "opening": ("承接03-3六要素JSON生成标准工单（WO-YYYYMMDD-NNN幂等）+ ERP并发查备件与缺件调拨"
                "+ EAM资质硬过滤与主管HITL派工 + 显式六态状态机 + 专家审核 + "
                "知识飞轮快照回滚 + MCP统一路由与Tool Selection Accuracy对比"),
    "samples": [{"q": s["q"], "expect": s["expect"]} for s in SAMPLES[:3]],
    "acceptance": [
        {"item": "六要素工单+WO-YYYYMMDD-NNN唯一键幂等+SQLite/字典TTL/JSONL三层降级+状态留痕",
         "method": "POST /api/wo03-4/workorder + GET /api/wo03-4/state"},
        {"item": "ERP异步并发+p95+超时重试Fallback库存未知阻断+缺件预警调拨草稿+未授权不扣库存",
         "method": "POST /api/wo03-4/inventory"},
        {"item": "EAM六态状态机+事件+资质硬过滤SEWL+主管审批+低权限越权告警",
         "method": "POST /api/wo03-4/dispatch"},
        {"item": "专家审核四结论+未审核不入KB+知识快照版本Commit回归Rollback+异常队列+MCP≥3工具对比",
         "method": "GET /api/wo03-4/flywheel + GET /api/wo03-4/mcp + GET /api/wo03-4/analysis"},
    ],
}

router = APIRouter(prefix="/api/wo03-4", tags=["wo03-4"])


class WorkorderReq(BaseModel):
    diagnosis: dict
    site_id: str = "East_China"
    operator: str = "supervisor"
    session_id: str = ""
    idempotency_key: str | None = None


class InventoryReq(BaseModel):
    parts: list[str] = ["SP-INV-IGBT-03"]
    site_id: str = "East_China"
    fault: str | None = None
    deduct: bool = False
    quantity: int = 1
    user: str = "viewer"
    approved: bool = False


class DispatchReq(BaseModel):
    workorder_id: str
    supervisor: str = "supervisor"
    decision: str = "pending"
    inventory_ok: bool = True
    only_recommend: bool = False


class ReviewReq(BaseModel):
    workorder_id: str
    decision: str = "通过"
    reviewer: str = "admin"
    comment: str = ""


@router.post("/workorder")
def workorder_endpoint(req: WorkorderReq):
    return create_workorder(req.diagnosis, site_id=req.site_id, operator=req.operator,
                            session_id=req.session_id, idempotency_key=req.idempotency_key)


@router.post("/inventory")
def inventory_endpoint(req: InventoryReq):
    r = erp.query_spares_sync(req.parts, req.site_id, fault=req.fault)
    out = dict(r)
    if req.deduct:
        part = req.parts[0]
        out["deduct"] = erp.deduct_inventory(part, req.quantity, req.user,
                                             approved=req.approved)
    return out


@router.post("/dispatch")
def dispatch_endpoint(req: DispatchReq):
    if req.only_recommend:
        return eam.prepare_dispatch(req.workorder_id, req.supervisor)
    prep = eam.prepare_dispatch(req.workorder_id, req.supervisor)
    if not prep["ok"] and prep["reason"] not in ("ILLEGAL_STATE",):
        return prep
    return eam.approve_and_dispatch(req.workorder_id, req.supervisor,
                                    decision=req.decision, inventory_ok=req.inventory_ok)


@router.get("/state")
def state_endpoint(workorder_id: str | None = None):
    if workorder_id:
        wo = get_workorder(workorder_id)
        return {"workorder_id": workorder_id, "exists": bool(wo),
                "workorder": wo, "logs": state_logs(workorder_id)}
    return {"states": list(STATES), "transitions": eam.TRANSITIONS,
            "recent_logs": state_logs(limit=50), "alerts": alerts()}


@router.get("/flywheel")
def flywheel_endpoint():
    return flywheel.analysis()


@router.post("/flywheel/publish")
def flywheel_publish_endpoint(regression_pass: bool = True, commit_sha: str | None = None):
    return flywheel.publish(regression_pass=regression_pass, commit_sha=commit_sha)


@router.get("/mcp")
def mcp_endpoint():
    return mcp.analysis()


@router.get("/analysis")
def analysis_endpoint():
    return analysis()


@router.get("/safety")
def safety_endpoint():
    return {"loto_steps": list(LOTO_STEPS), "six_elements": list(FIELDS),
            "schema": workorder_schema(),
            "gate": safety_gate_report(build_diagnosis(0)),
            "threshold": 0.75,
            "users": list(USERS),
            "permissions": {"viewer_create": require_permission("viewer", "create_workorder")["reason"],
                            "viewer_deduct": require_permission("viewer", "deduct_inventory")["reason"]}}


def chat_turn(query: str, session_id: str = "default") -> dict:
    """统一平台对话入口；内部异步已在 erp.run_async 中处理运行 loop。"""
    return _chat_turn(query, session_id)
