"""诊断接口：一句话故障诊断、历史诊断、维修反馈（知识飞轮入口）。"""
import json
from datetime import datetime
from pathlib import Path
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException

from app import config, database
from app.agent.pipeline import get_pipeline
from app.agent.state import AgentState
from app.models import DiagnoseRequest, FeedbackRequest
from app.observability.audit import AuditService
from app.security.auth import authenticate, ensure_base, require
from app.security.redact import mask

router = APIRouter(prefix="/api/v1", tags=["诊断"])


@router.post("/diagnose")
def diagnose(body: DiagnoseRequest, user: Dict = Depends(authenticate)) -> Dict:
    """工业故障诊断：返回六字段结论、证据链、Trace 与成本。"""
    device_no = body.device_no or ""
    if device_no:
        dev = database.query_one("SELECT base FROM devices WHERE device_no=?", (device_no,))
        if dev:
            ensure_base(user, dev["base"])
    if body.create_workorder:
        require("workorder")(user)
    state = AgentState(question=body.text, username=user["sub"],
                       base=user["base"], device_no=device_no,
                       create_workorder=body.create_workorder,
                       scada_mode=body.scada_mode or "")
    try:
        data = get_pipeline().diagnose(state)
    except HTTPException:
        raise
    except Exception as exc:
        AuditService.log(user["sub"], user["role"], user["base"], "DIAGNOSE_ERROR",
                         "POST", "/api/v1/diagnose", 500, {"error": str(exc)})
        raise HTTPException(status_code=500, detail=f"诊断执行失败：{exc}")
    AuditService.log(user["sub"], user["role"], user["base"], "DIAGNOSE", "POST",
                     "/api/v1/diagnose", 200,
                     {"trace_id": data.get("trace_id"), "device_no": data.get("device_no"),
                      "fault_code": (data.get("result") or {}).get("fault_code"),
                      "question": mask(body.text)[:200]})
    return {"code": 200, "message": "success", "data": data}


@router.get("/diagnoses")
def recent_diagnoses(limit: int = 20, user: Dict = Depends(authenticate)) -> Dict:
    """最近诊断记录（非管理员只看本基地设备）。"""
    rows = database.query(
        "SELECT d.*, dev.base AS device_base FROM diagnoses d "
        "LEFT JOIN devices dev ON dev.device_no=d.device_no ORDER BY d.id DESC LIMIT ?",
        (min(limit, 100),))
    if user["role"] != "admin":
        rows = [r for r in rows if not r.get("device_base") or r["device_base"] == user["base"]]
    return {"code": 200, "message": "success", "data": rows}


@router.post("/feedback")
def feedback(body: FeedbackRequest, user: Dict = Depends(require("workorder"))) -> Dict:
    """维修结果反馈：写入反馈池，供工单05 数据飞轮复核、脱敏、入库。"""
    from app.tools.eam import EamClient
    result = EamClient.feedback(body.work_order_no, body.result, body.actual_hours,
                                body.replaced_parts, body.note, user["sub"])
    if result.get("status") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail="工单不存在")
    pool = Path(config.DATA_DIR) / "feedback"
    pool.mkdir(parents=True, exist_ok=True)
    record = {"work_order_no": body.work_order_no, "result": mask(body.result)[:1000],
              "actual_hours": body.actual_hours, "replaced_parts": body.replaced_parts,
              "note": mask(body.note)[:500], "by": user["sub"],
              "at": datetime.now().isoformat(timespec="seconds"), "status": "PENDING_REVIEW"}
    with open(pool / "feedback.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    AuditService.log(user["sub"], user["role"], user["base"], "FEEDBACK", "POST",
                     "/api/v1/feedback", 200, {"work_order_no": body.work_order_no})
    return {"code": 200, "message": "success", "data": result}
