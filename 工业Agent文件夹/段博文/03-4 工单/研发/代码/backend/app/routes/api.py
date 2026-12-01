"""
工单03-4 HTTP 接口层。
"""
import json
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel

from app import config
from app.mcp.router import MCPToolRouter, compare_routers
from app.models import DispatchApprovalRequest, ExpertReviewRequest, FeedbackRequest
from app.services.dispatch import get_dispatch
from app.services.erp import get_erp
from app.services.knowledge import get_knowledge
from app.services.permission import PermissionDenied, get_permission
from app.services.review import get_review_service
from app.services.workorder import WorkOrderIntercepted, get_workorder_service
from app.storage import get_stores

router = APIRouter(prefix="/api/v1")


def ok(data):
    return {"code": 200, "message": "success", "data": data}


class CreateRequest(BaseModel):
    diagnosis: Optional[dict] = None
    use_sample: bool = True
    scenario: str = "normal"


class ERPQueryRequest(BaseModel):
    part_no: str
    site_id: str = "East_China"
    scenario: str = "normal"


class TransitionRequest(BaseModel):
    to_status: str
    operator: str = "王主管"
    reason: str = ""


class ToolCallRequest(BaseModel):
    query: str
    arguments: Optional[dict] = None


@router.get("/health")
def health():
    return ok({"status": "UP", "app": config.APP_NAME, "version": config.APP_VERSION})


@router.get("/meta")
def meta():
    stores = get_stores()
    orders = stores.db.list()
    mcp = MCPToolRouter()
    return ok({
        "app": config.APP_NAME, "version": config.APP_VERSION,
        "sites": [{"site_id": "East_China", "name": "山东港口·青岛港"},
                  {"site_id": "South_China", "name": "广东港口·深圳港"},
                  {"site_id": "Southwest", "name": "西南基地"}],
        "statuses": ["待创建", "待审批", "已派工", "维修中", "待审核", "已关闭", "已取消"],
        "roles": ["technician", "supervisor", "expert", "admin"],
        "weights": config.DISPATCH_WEIGHTS,
        "workorder_count": len(orders),
        "tools": [t["name"] for t in mcp.tools],
        "samples": ["主起升变频器 ERR04，需查 IGBT 模块库存并派工", "二车间变频器 F0004 过温，查风扇库存"],
    })


@router.post("/workorders/from-diagnosis")
async def create_from_diagnosis(request: CreateRequest):
    """承接 03-3 诊断 JSON 自动生成工单。"""
    diagnosis = request.diagnosis
    if diagnosis is None:
        path = config.DATA_DIR / "diagnosis_sample.json"
        diagnosis = json.loads(path.read_text(encoding="utf-8"))
    try:
        order = await get_workorder_service().create_from_diagnosis(diagnosis, scenario=request.scenario)
        return ok(order)
    except WorkOrderIntercepted as exc:
        raise HTTPException(status_code=422, detail={"type": "WORKORDER_INTERCEPTED", "reasons": str(exc)})


@router.get("/workorders")
def list_workorders(status: str = None, site: str = None):
    return ok(get_workorder_service().list(status, site))


@router.get("/workorders/{workorder_id}")
def get_workorder(workorder_id: str):
    order = get_workorder_service().get(workorder_id)
    if not order:
        raise HTTPException(status_code=404, detail="工单不存在")
    docs = get_stores().docs.get(workorder_id) or {}
    return ok({"order": order, "transitions": get_workorder_service().transitions(workorder_id),
               "events": docs.get("events", [])})


@router.post("/workorders/{workorder_id}/dispatch")
def dispatch_workorder(workorder_id: str, request: DispatchApprovalRequest,
                       x_role: str = Header("supervisor")):
    """维修主管审批派工（写操作，需 supervisor 角色）。"""
    try:
        order = get_workorder_service().approve_dispatch(
            workorder_id, request.technician_id, request.reviewer, role=x_role)
        return ok(order)
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/workorders/{workorder_id}/feedback")
def submit_feedback(workorder_id: str, request: FeedbackRequest, x_role: str = Header("technician")):
    try:
        return ok(get_review_service().submit_feedback(workorder_id, request, role=x_role))
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/workorders/{workorder_id}/review")
def expert_review(workorder_id: str, request: ExpertReviewRequest, x_role: str = Header("expert")):
    try:
        return ok(get_review_service().expert_review(workorder_id, request, role=x_role))
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/workorders/{workorder_id}/transition")
def transition(workorder_id: str, request: TransitionRequest):
    try:
        return ok(get_workorder_service().transition(workorder_id, request.to_status,
                                                    request.operator, request.reason))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/workorders/{workorder_id}/cancel")
def cancel(workorder_id: str, operator: str = "王主管"):
    try:
        return ok(get_workorder_service().cancel(workorder_id, operator))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/erp/query")
def erp_query(request: ERPQueryRequest):
    """ERP 备件查询（同步包装，供前端单独演示）。"""
    import asyncio
    result = asyncio.run(get_erp().query_spare_inventory(request.part_no, request.site_id, request.scenario))
    return ok(result)


@router.get("/erp/latency")
def erp_latency():
    return ok(get_erp().latency_stats())


# ---------- 跨工单工具契约（供 03-3 备件 / 派工 Agent 调用） ----------
@router.post("/tools/erp/query_spare_inventory")
async def tool_erp_query(payload: dict):
    """备件库存查询契约：03-3 备件 Agent 以该路径获取库存结论。"""
    result = await get_erp().query_spare_inventory(
        payload.get("part_no", ""), payload.get("site_id", "East_China"),
        payload.get("scenario", "normal"))
    return ok(result)


@router.post("/tools/eam/match_technicians")
def tool_match_technicians(payload: dict):
    """人员匹配契约：03-3 派工 Agent 以该路径获取推荐名单。"""
    site_id = payload.get("site_id", "East_China")
    skill = payload.get("skill", "电气维修")
    limit = int(payload.get("limit", 3))
    certifications = get_dispatch().required_certifications(skill, True)
    return ok(get_dispatch().recommend(site_id, skill, certifications, limit=limit))


@router.get("/knowledge/versions")
def knowledge_versions():
    return ok({"versions": get_knowledge().versions(), "current": _current_version()})


def _current_version():
    path = config.KNOWLEDGE_DIR / "current_version.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@router.get("/knowledge/exceptions")
def knowledge_exceptions():
    return ok(get_knowledge().exception_queue())


@router.post("/knowledge/rollback/{version}")
def knowledge_rollback(version: str):
    try:
        return ok(get_knowledge().rollback(version))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/tools")
def list_tools():
    """MCP 动态发现：返回工具 name / description / inputSchema / requiresApproval。"""
    mcp = MCPToolRouter()
    return ok({"protocol": config.MCP_PROTOCOL_VERSION, "server": config.MCP_SERVER_NAME,
               "discovered": len(mcp.tools), "tools": mcp.tools, "trace": mcp.trace})


@router.post("/tools/call")
def call_tool(request: ToolCallRequest):
    mcp = MCPToolRouter()
    result = mcp.call(request.query, request.arguments)
    return ok({"selection": result["tool"], "arguments": result["arguments"],
               "result": result["result"], "trace": mcp.trace})


@router.get("/tools/compare")
def tools_compare():
    path = config.DATA_DIR / "golden_tool_cases.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return ok(compare_routers(cases))


@router.get("/technicians")
def technicians():
    return ok(get_dispatch().data)


@router.get("/permissions/denied")
def denied():
    return ok(get_permission().denied_attempts())


@router.get("/events")
def events(limit: int = Query(50, ge=1, le=500)):
    path = config.LOG_DIR / "workorder_events.jsonl"
    if not path.exists():
        return ok([])
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return ok(rows[-limit:][::-1])


@router.post("/eam/workorder/create_and_dispatch")
def eam_contract(payload: dict):
    """Mock EAM 契约端点：验证调用方是否带审批信息。"""
    if not payload.get("approved_by"):
        raise HTTPException(status_code=403, detail="缺少维修主管审批，禁止创建 EAM 工单")
    if not payload.get("safety_passed"):
        raise HTTPException(status_code=403, detail="安全校验未通过")
    return ok({"eam_workorder_no": "EAM-MOCK-" + str(abs(hash(str(payload))) % 10000),
               "status": "DISPATCHED", "data_status": "MOCK"})
