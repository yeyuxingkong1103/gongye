"""业务接口：设备、备件、工单、EAM 回调、拍照上传与离线包。"""
import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile

from app import config, database
from app.knowledge.kb_loader import KnowledgeService
from app.models import ReviewRequest, WorkOrderCreate, WorkOrderEvent
from app.observability.audit import AuditService
from app.security.auth import authenticate, ensure_base, require
from app.security.guard import SafetyGuard
from app.tools.eam import EamClient

router = APIRouter(prefix="/api/v1", tags=["业务"])


@router.get("/devices")
def list_devices(user: Dict = Depends(authenticate)) -> Dict:
    """设备台账：按基地数据域过滤。"""
    rows = database.query("SELECT * FROM devices ORDER BY base, device_no")
    if user["role"] != "admin":
        rows = [r for r in rows if r["base"] == user["base"]]
    for row in rows:
        row["points"] = json.loads(row.pop("points_json") or "[]")
    return {"code": 200, "message": "success", "data": rows}


@router.get("/devices/{device_no}")
def device_detail(device_no: str, user: Dict = Depends(authenticate)) -> Dict:
    """设备详情 + 最近工单。"""
    row = database.query_one("SELECT * FROM devices WHERE device_no=?", (device_no,))
    if not row:
        raise HTTPException(status_code=404, detail="设备不存在")
    ensure_base(user, row["base"])
    row["points"] = json.loads(row.pop("points_json") or "[]")
    orders = database.query("SELECT work_order_no,status,priority,created_at FROM work_orders "
                            "WHERE device_no=? ORDER BY id DESC LIMIT 10", (device_no,))
    return {"code": 200, "message": "success", "data": {"device": row, "work_orders": orders}}


@router.get("/spares")
def list_spares(code: str = "", keyword: str = "", user: Dict = Depends(authenticate)) -> Dict:
    """备件库存查询：支持按故障码映射或名称/型号关键词。"""
    svc = KnowledgeService.get()
    items = svc.find_spares(code, keyword, 20) if (code or keyword) else database.query(
        "SELECT * FROM spare_parts ORDER BY part_no LIMIT 50")
    return {"code": 200, "message": "success", "data": items}


@router.get("/knowledge/search")
def knowledge_search(q: str, device_no: str = "", user: Dict = Depends(require("diagnose"))) -> Dict:
    """知识检索调试接口：返回命中证据与分数，供现场核对依据。"""
    svc = KnowledgeService.get()
    result = svc.retriever.retrieve(q, device_no, "")
    return {"code": 200, "message": "success", "data": {
        "profile": result.profile, "normalized": result.normalized_query,
        "codes": result.codes, "evidence": result.evidence}}


@router.get("/workorders")
def list_workorders(status: str = "", device_no: str = "", limit: int = 50,
                    user: Dict = Depends(authenticate)) -> Dict:
    """工单列表：按基地/状态/设备过滤。"""
    sql, params = "SELECT * FROM work_orders WHERE 1=1", []
    if user["role"] != "admin":
        sql += " AND base=?"
        params.append(user["base"])
    if status:
        sql += " AND status=?"
        params.append(status)
    if device_no:
        sql += " AND device_no=?"
        params.append(device_no)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(min(limit, 200))
    rows = database.query(sql, params)
    for row in rows:
        row["payload"] = json.loads(row.pop("payload_json") or "{}")
    return {"code": 200, "message": "success", "data": rows}


@router.get("/workorders/{work_order_no}")
def workorder_detail(work_order_no: str, user: Dict = Depends(authenticate)) -> Dict:
    """工单详情 + 状态流转事件。"""
    row = database.query_one("SELECT * FROM work_orders WHERE work_order_no=?", (work_order_no,))
    if not row:
        raise HTTPException(status_code=404, detail="工单不存在")
    ensure_base(user, row["base"])
    row["payload"] = json.loads(row.pop("payload_json") or "{}")
    events = database.query("SELECT event_id,event_type,source,created_at,payload_json "
                            "FROM work_order_events WHERE work_order_no=? ORDER BY id", (work_order_no,))
    return {"code": 200, "message": "success", "data": {"work_order": row, "events": events}}


@router.post("/workorders")
def create_workorder(body: WorkOrderCreate, user: Dict = Depends(require("workorder"))) -> Dict:
    """手工补录工单（多端）。"""
    device = database.query_one("SELECT * FROM devices WHERE device_no=?", (body.device_no,))
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    ensure_base(user, device["base"])
    result = EamClient().create(body.device_no, device["base"], body.fault_code,
                                body.fault_class, user["sub"], body.description,
                                body.trace_id, confidence=1.0, priority=body.priority)
    AuditService.log(user["sub"], user["role"], user["base"], "WORKORDER_CREATE", "POST",
                     "/api/v1/workorders", 200, {"work_order_no": result.get("work_order_no")})
    return {"code": 200, "message": "success", "data": result}


@router.post("/workorders/{work_order_no}/review")
def review_workorder(work_order_no: str, body: ReviewRequest,
                     user: Dict = Depends(require("review"))) -> Dict:
    """专家远程审核。"""
    if body.work_order_no != work_order_no:
        raise HTTPException(status_code=400, detail="工单号不一致")
    order = database.query_one("SELECT base FROM work_orders WHERE work_order_no=?", (work_order_no,))
    if not order:
        raise HTTPException(status_code=404, detail="工单不存在")
    ensure_base(user, order["base"])
    result = EamClient.review(work_order_no, body.decision, body.comment, user["sub"])
    AuditService.log(user["sub"], user["role"], user["base"], "WORKORDER_REVIEW", "POST",
                     f"/api/v1/workorders/{work_order_no}/review", 200,
                     {"decision": body.decision, "comment": body.comment})
    return {"code": 200, "message": "success", "data": result}


@router.post("/webhooks/eam")
def eam_webhook(body: WorkOrderEvent, x_eam_token: Optional[str] = Header(None)) -> Dict:
    """EAM 状态回调：事件 ID 幂等，重复推送返回 DUPLICATE。"""
    expected = config.JWT_SECRET[:16]
    if x_eam_token != expected:
        raise HTTPException(status_code=401, detail="Webhook 鉴权失败")
    result = EamClient().handle_webhook(body.model_dump())
    if result["status"] == "NOT_FOUND":
        raise HTTPException(status_code=404, detail="工单不存在")
    return {"code": 200, "message": result["status"], "data": result}


@router.post("/uploads")
async def upload(file: UploadFile = File(...), kind: str = Form("fault_scene"),
                 device_no: str = Form(""), user: Dict = Depends(require("workorder"))) -> Dict:
    """拍照上传（设备铭牌/故障报警/现场照片），并做轻量铭牌解析。"""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="仅支持 png/jpg/jpeg/webp")
    safe_name = f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}{suffix}"
    target = Path(config.UPLOAD_DIR) / safe_name
    with target.open("wb") as fh:
        shutil.copyfileobj(file.file, fh, length=1024 * 1024)
        if target.stat().st_size > 8 * 1024 * 1024:
            fh.close()
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=413, detail="图片不能超过 8MB")
    parsed = KnowledgeService.get()  # 触发知识服务初始化，复用文档解析器
    from app.knowledge.document_parser import DocumentParser
    info = DocumentParser().parse_nameplate(file.filename or safe_name)
    device_no = device_no or info["device_no"]
    database.execute(
        """INSERT INTO uploads(filename,kind,device_no,username,path,note,created_at)
           VALUES(?,?,?,?,?,?,?)""",
        (file.filename or safe_name, kind, device_no, user["sub"], str(target),
         info["note"], datetime.now().isoformat(timespec="seconds")))
    AuditService.log(user["sub"], user["role"], user["base"], "UPLOAD", "POST",
                     "/api/v1/uploads", 200, {"kind": kind, "device_no": device_no})
    return {"code": 200, "message": "success", "data": {
        "filename": safe_name, "kind": kind, "device_no": device_no,
        "note": "已保存到内网附件目录；OCR 铭牌解析为教学演示，需人工核对" if parsed else ""}}


@router.get("/offline/bundle")
def offline_bundle(device_no: str, user: Dict = Depends(authenticate)) -> Dict:
    """离线包：车间断网时缓存设备档案、备件、安全红线与工单，恢复后同步。"""
    device = database.query_one("SELECT * FROM devices WHERE device_no=?", (device_no,))
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    ensure_base(user, device["base"])
    svc = KnowledgeService.get()
    codes = [c for c in (device.get("fault_codes") or "").split(",") if c]
    spares = []
    for code in codes:
        spares.extend(svc.find_spares(code, limit=3))
    orders = database.query(
        "SELECT work_order_no,device_no,status,priority,fault_code,assignee,updated_at "
        "FROM work_orders WHERE device_no=? ORDER BY id DESC LIMIT 20", (device_no,))
    cases = [c for c in svc.chunks if "案例" in c.section][:8]
    return {"code": 200, "message": "success", "data": {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "device": device, "work_orders": orders, "spares": spares,
        "redlines": SafetyGuard.redline_summary(),
        "knowledge": [{"doc_id": c.doc_id, "section": c.section, "content": c.content[:600]} for c in cases],
        "ttl_seconds": 86400,
    }}
