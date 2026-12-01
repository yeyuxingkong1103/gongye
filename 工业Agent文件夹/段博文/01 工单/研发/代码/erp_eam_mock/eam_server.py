"""EAM 工单服务（FastAPI Mock）。

契约：
- POST /api/eam/v1/workorder/create_and_dispatch  6 要素 JSON → 建单 + 智能派工
- GET  /api/eam/v1/technicians                    技师技能/负荷查询
- POST /api/eam/v1/workorder/{no}/transition      工单状态机流转
- GET  /                                          中文工单看板（截图用）

红线：confidence_score < 0.75 → status=PENDING_EXPERT_REVIEW，不自动派工。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from jsonschema import Draft7Validator

from scada_connector.config import CODE_ROOT, EamConfig

app = FastAPI(title="EAM 工单服务", version="1.0.0")

SCHEMA_PATH = CODE_ROOT / "schemas" / "workorder_6elements.schema.json"
# 工单号段固定为设计基准日，便于验收逐条比对
WO_PREFIX_DATE = "2025-1127"
SLA_HOURS = {"P0": 2, "P1": 4, "P2": 24}
TZ = timezone(timedelta(hours=8))

# 工单状态机：仅允许白名单内的迁移，防止跳步
ALLOWED_TRANSITIONS = {
    "PENDING_EXPERT_REVIEW": ["DISPATCHED", "CANCELLED"],
    "PENDING_DISPATCH": ["DISPATCHED", "CANCELLED"],
    "DISPATCHED": ["ACCEPTED", "CANCELLED"],
    "ACCEPTED": ["REPAIRING"],
    "REPAIRING": ["PENDING_ACCEPTANCE"],
    "PENDING_ACCEPTANCE": ["CLOSED"],
    "CLOSED": [],
}

_WORKORDERS: List[Dict[str, Any]] = []
_TECHS: List[Dict[str, Any]] = []
_WO_SEQ = 0


def _load_schema() -> Dict[str, Any]:
    """读取并缓存 6 要素 Schema。"""
    if not hasattr(_load_schema, "_cache"):
        _load_schema._cache = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return _load_schema._cache


def _load_techs() -> List[Dict[str, Any]]:
    """加载技师花名册。"""
    global _TECHS
    if not _TECHS:
        _TECHS = json.loads(EamConfig.ROSTER_PATH.read_text(encoding="utf-8"))["technicians"]
    return _TECHS


def _validate_workorder(payload: Dict[str, Any]) -> List[str]:
    """用 jsonschema 校验 6 要素，返回全部错误信息（为空即通过）。"""
    validator = Draft7Validator(_load_schema())
    errors = []
    for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.path)):
        path = "/".join(str(p) for p in err.path) or "<root>"
        errors.append(f"{path}: {err.message}")
    return errors


def _pick_technician(skill: str, site_id: str) -> Optional[Dict[str, Any]]:
    """按技能 + 站点 + 负荷 + 证书有效期挑选技师，负荷最低者优先。"""
    today = datetime.now(TZ).date().isoformat()
    candidates = [
        t for t in _load_techs()
        if t["site_id"] == site_id
        and skill in t["skills"]
        and t["load"] < t["max_load"]
        and t["cert_expire"] >= today
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda t: (t["load"], t["tech_id"]))[0]


def _sla_due(urgency: str) -> str:
    """按紧急级别推算 SLA 截止时间（含 +08:00 时区）。"""
    hours = SLA_HOURS.get(urgency, 24)
    return (datetime.now(TZ) + timedelta(hours=hours)).replace(microsecond=0).isoformat()


def _spare_reservation(spares: List[Dict[str, Any]]) -> str:
    """备件预占结论：全部在库 RESERVED，部分缺件 PARTIAL，无备件 NONE。"""
    if not spares:
        return "NONE"
    if any(s.get("stock_status") != "INSTOCK" for s in spares):
        return "PARTIAL"
    return "RESERVED"


@app.post("/api/eam/v1/workorder/create_and_dispatch")
async def create_and_dispatch(request: Request) -> Dict[str, Any]:
    """建单 + 派工：先 Schema 校验，再按置信度分流，最后匹配技师。"""
    global _WO_SEQ
    body = await request.json()
    # 兼容 {"workorder": {...}} 与直接传 6 要素两种形态
    workorder = body.get("workorder") if isinstance(body, dict) and isinstance(body.get("workorder"), dict) else body

    errors = _validate_workorder(workorder)
    if errors:
        # 422 表示语义不可处理，明细回传给调用方修复字段
        return JSONResponse(status_code=422, content={"detail": "6 要素 Schema 校验未通过", "errors": errors})

    _WO_SEQ += 1
    wo_no = f"WO-{WO_PREFIX_DATE}-{_WO_SEQ:03d}"
    confidence = float(workorder["confidence_score"])
    level = workorder["estimated_hours_and_level"]
    spare_status = _spare_reservation(workorder.get("required_spares", []))

    record: Dict[str, Any] = {
        "workorder_no": wo_no,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "device_id": workorder["fault_classification"]["device_id"],
        "fault_type": workorder["fault_classification"]["fault_type"],
        "fault_code": workorder["fault_classification"]["fault_code"],
        "confidence_score": confidence,
        "urgency_level": level["urgency_level"],
        "spare_reservation": spare_status,
        "spare_shortage_warning": bool(workorder.get("spare_shortage_warning", False)),
    }

    # 置信度红线：低于 0.75 一律人工复核，不占用技师产能
    if confidence < EamConfig.CONFIDENCE_THRESHOLD:
        record.update(
            {
                "status": "PENDING_EXPERT_REVIEW",
                "dispatch_mode": "MANUAL_REVIEW",
                "assignee": None,
                "sla_due": None,
                "review_reason": f"置信度 {confidence} < {EamConfig.CONFIDENCE_THRESHOLD}，转资深专家复核",
            }
        )
        _WORKORDERS.append(record)
        return record

    tech = _pick_technician(level["assignee_skill_required"], workorder.get("site_id", EamConfig.SITE_ID))
    if tech is None:
        record.update(
            {
                "status": "PENDING_DISPATCH",
                "dispatch_mode": "MANUAL",
                "assignee": None,
                "sla_due": _sla_due(level["urgency_level"]),
                "review_reason": "无满足技能/站点且负荷未满的技师，转人工派工",
            }
        )
        _WORKORDERS.append(record)
        return record

    # 派工成功：占用一个负荷位
    tech["load"] += 1
    record.update(
        {
            "status": "DISPATCHED",
            "dispatch_mode": "AUTO",
            "assignee": {"name": tech["name"], "skill": level["assignee_skill_required"], "load": tech["load"]},
            "sla_due": _sla_due(level["urgency_level"]),
        }
    )
    _WORKORDERS.append(record)
    return record


@app.get("/api/eam/v1/technicians")
def technicians(skill: Optional[str] = Query(None), site_id: Optional[str] = Query(None)) -> Dict[str, Any]:
    """技师查询：按技能标签与站点过滤，返回负荷与证书有效期。"""
    rows = _load_techs()
    if skill:
        rows = [t for t in rows if skill in t["skills"]]
    if site_id:
        rows = [t for t in rows if t["site_id"] == site_id]
    return {"total": len(rows), "items": rows}


@app.post("/api/eam/v1/workorder/{wo_no}/transition")
async def transition(wo_no: str, request: Request) -> Dict[str, Any]:
    """工单状态流转：校验状态机白名单后更新状态。"""
    body = await request.json()
    target = str(body.get("to", "")).upper()
    for record in _WORKORDERS:
        if record["workorder_no"] == wo_no:
            allowed = ALLOWED_TRANSITIONS.get(record["status"], [])
            if target not in allowed:
                raise HTTPException(
                    status_code=400,
                    detail=f"非法状态迁移：{record['status']} → {target}，允许 {allowed}",
                )
            record["status"] = target
            record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
            return {"workorder_no": wo_no, "status": target, "allowed_next": ALLOWED_TRANSITIONS[target]}
    raise HTTPException(status_code=404, detail="Workorder not found")


@app.get("/api/eam/v1/workorders")
def workorders() -> Dict[str, Any]:
    """工单列表（看板与验收共用）。"""
    return {"total": len(_WORKORDERS), "items": _WORKORDERS}


@app.get("/health")
def health() -> JSONResponse:
    """健康检查。"""
    return JSONResponse({"status": "UP", "service": "eam", "workorders": len(_WORKORDERS)})


def _render_rows() -> str:
    """渲染工单表格行，人工复核单标黄、缺件单标红。"""
    if not _WORKORDERS:
        return "<tr><td colspan='8' class='empty'>暂无工单，调用 create_and_dispatch 后自动出现</td></tr>"
    rows = []
    for w in _WORKORDERS:
        cls = "warn" if w["status"] == "PENDING_EXPERT_REVIEW" else ("ok" if w["status"] == "DISPATCHED" else "")
        spare = "缺件预警" if w.get("spare_shortage_warning") else w.get("spare_reservation", "-")
        assignee = w["assignee"]["name"] if w.get("assignee") else "待人工"
        rows.append(
            "<tr class='%s'><td class='mono'>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td class='num'>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (cls, w["workorder_no"], w["device_id"], w["fault_code"], w["fault_type"],
               w["confidence_score"], w["status"], assignee, spare)
        )
    return "\n".join(rows)


EAM_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>EAM 智能工单看板</title>
<style>
 body{margin:0;background:#f4f6f9;color:#1f2933;font-family:"Microsoft YaHei",Arial,sans-serif}
 header{background:linear-gradient(90deg,#0b3d2e,#1a7f37);color:#fff;padding:20px 30px}
 h1{margin:0;font-size:21px} .sub{font-size:12px;opacity:.88;margin-top:6px}
 .cards{display:flex;gap:14px;padding:18px 30px 6px}
 .card{flex:1;background:#fff;border-radius:8px;padding:14px 18px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
 .k{font-size:12px;color:#7b8794} .v{font-size:24px;font-weight:bold;margin-top:4px}
 main{padding:10px 30px 30px}
 table{border-collapse:collapse;width:100%;background:#fff;font-size:12.5px;box-shadow:0 1px 3px rgba(0,0,0,.06)}
 th{background:#eaf1ec;padding:9px 8px;text-align:left;color:#4a5b52}
 td{padding:8px;border-top:1px solid #eef2f7}
 .mono{font-family:Consolas,monospace;color:#0b6b3a}
 .num{text-align:right} .warn td{background:#fff8e5} .ok td{background:#f2fbf5}
 .empty{text-align:center;color:#9aa5b1;padding:26px}
 footer{padding:8px 30px 20px;color:#7b8794;font-size:12px}
</style></head><body>
<header><h1>EAM 智能工单看板 · 诊断结论自动派工</h1>
<div class="sub">准入：6 要素 JSON Schema 校验 · 置信度 ≥0.75 自动派工，&lt;0.75 转专家复核</div></header>
<div class="cards">__CARDS__</div>
<main><table><thead><tr><th>工单号</th><th>设备号</th><th>故障码</th><th>故障类型</th>
<th>置信度</th><th>状态</th><th>受理技师</th><th>备件</th></tr></thead>
<tbody>__ROWS__</tbody></table></main>
<footer>状态机：PENDING_EXPERT_REVIEW → DISPATCHED → ACCEPTED → REPAIRING → PENDING_ACCEPTANCE → CLOSED</footer>
</body></html>"""


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    """中文工单看板：工单量、自动派工量、待复核量、技师负荷。"""
    techs = _load_techs()
    auto = sum(1 for w in _WORKORDERS if w.get("dispatch_mode") == "AUTO")
    review = sum(1 for w in _WORKORDERS if w["status"] == "PENDING_EXPERT_REVIEW")
    cards = (
        f"<div class='card'><div class='k'>工单总数</div><div class='v'>{len(_WORKORDERS)}</div></div>"
        f"<div class='card'><div class='k'>自动派工</div><div class='v'>{auto}</div></div>"
        f"<div class='card'><div class='k'>待专家复核</div><div class='v' style='color:#d97706'>{review}</div></div>"
        f"<div class='card'><div class='k'>在线技师</div><div class='v'>{len(techs)}</div></div>"
    )
    return EAM_HTML.replace("__CARDS__", cards).replace("__ROWS__", _render_rows())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=EamConfig.HOST, port=EamConfig.PORT, log_level="info")
