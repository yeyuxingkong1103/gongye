"""EAM 工单创建 / 智能派工 / 显式状态机（全 MOCK，data_status=MOCK）。

- 六态状态机：待创建→待审批→已派工→维修中→待审核→已关闭；每次流转写事件日志。
- 资质硬过滤优先于加权评分 S/E/W/L；无"高压电工持证"不得执行高压作业。
- 主管 Human-in-the-loop：未确认不得派工/扣减/调拨；审批人/时间/结论写日志。
- 低权限越权：拒绝 + 告警（与 erp.py 共用 security.require_permission）。
"""
from __future__ import annotations

from common.tools import TECHNICIANS, eam_candidates
from common.config import MOCK

from schema import STATES, now_iso
from security import require_permission
from storage import get_workorder, log_state_change, update_workorder

TRANSITIONS = {
    "待创建": ("待审批",),
    "待审批": ("已派工", "待创建"),
    "已派工": ("维修中",),
    "维修中": ("待审核",),
    "待审核": ("已关闭", "维修中"),
    "已关闭": (),
}

SKILL_SYNONYMS = (
    ("高压", "高压电工持证"),
    ("PLC", "PLC维修"),
    ("伺服", "伺服维修"),
    ("变频", "变频器维修"),
)


def require_skill_from(workorder: dict) -> str:
    text = str(workorder.get("estimated_hours_and_level", {}).get("assignee_skill_required", ""))
    for kw, skill in SKILL_SYNONYMS:
        if kw in text:
            return skill
    return "变频器维修"


def transition(workorder_id: str, to_status: str, operator: str, *,
               event: str = "STATE_CHANGE", detail: dict | None = None) -> dict:
    """显式状态流转：非法跃迁拒绝，合法流转记录前值/后值/操作人/时间。"""
    wo = get_workorder(workorder_id)
    if not wo:
        return {"ok": False, "reason": "WORKORDER_NOT_FOUND"}
    cur = wo.get("status")
    if to_status not in TRANSITIONS.get(cur, ()):
        return {"ok": False, "reason": "ILLEGAL_TRANSITION", "from": cur, "to": to_status}
    wo["status"] = to_status
    update_workorder(wo)
    rec = log_state_change(workorder_id, cur, to_status, operator, event, detail)
    return {"ok": True, "from": cur, "to": to_status, "record": rec}


def recommend_technicians(required_skill: str, site_id: str = "East_China") -> dict:
    """先资质硬过滤，再 S/E/W/L 加权评分（复用 common.tools.eam_candidates）。"""
    hard = [t for t in TECHNICIANS if t["site"] == site_id and required_skill in t["skills"]]
    ranked = eam_candidates(required_skill, site_id)
    # 不变量：硬过滤后再评分，任何无资质者不得进入推荐名单
    assert all(required_skill in c["skills"] and c["site"] == site_id for c in ranked)
    candidates = []
    for c in ranked:
        t = next(x for x in TECHNICIANS if x["id"] == c["id"])
        S, E = 1.0, min(1.0, t["exp"] / 10)
        W, L = 1.0 - min(1.0, t["load"] / 5), 1.0
        candidates.append({
            **c,
            "breakdown": {"S": S, "E": round(E, 3), "W": round(W, 3), "L": L},
            "match_reason": (f"资质符合={required_skill}；经验{t['exp']}年(E={E:.2f})；"
                             f"负荷{t['load']}(W={W:.2f})；同基地(L=1.0)"),
        })
    return {
        "required_skill": required_skill,
        "site_id": site_id,
        "hard_filter": {"eligible": [t["id"] for t in hard], "excluded": [
            t["id"] for t in TECHNICIANS
            if t["site"] != site_id or required_skill not in t["skills"]]},
        "candidates": candidates,
        "formula": "score=0.4*S+0.25*E+0.2*W+0.15*L；资质硬过滤先于评分",
        "data_status": MOCK,
    }


def prepare_dispatch(workorder_id: str, supervisor: str, *, site_id: str | None = None) -> dict:
    """生成推荐名单并进入待审批；此步不派工、不扣库存、不调拨。"""
    perm = require_permission(supervisor, "approve_dispatch")
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"]}
    wo = get_workorder(workorder_id)
    if not wo:
        return {"ok": False, "reason": "WORKORDER_NOT_FOUND"}
    if wo["status"] not in ("待创建", "待审批"):
        return {"ok": False, "reason": "ILLEGAL_STATE", "status": wo["status"]}
    skill = require_skill_from(wo)
    rec = recommend_technicians(skill, site_id or wo["site_id"])
    if not rec["candidates"]:
        return {"ok": False, "reason": "NO_QUALIFIED_TECHNICIAN", "recommendation": rec}
    wo["dispatch"] = {
        "status": "PENDING_APPROVAL", "recommendations": rec,
        "approver": None, "approved_at": None, "decision": None,
        "assignee_id": None, "requires_approval": True, "data_status": MOCK,
    }
    update_workorder(wo)
    if wo["status"] == "待创建":
        tr = transition(workorder_id, "待审批", supervisor, event="DISPATCH_PREPARED",
                        detail={"candidates": [c["id"] for c in rec["candidates"]]})
        if not tr["ok"]:
            return tr
    return {"ok": True, "workorder_id": workorder_id, "status": "待审批",
            "recommendation": rec, "note": "仅生成推荐名单；未确认不得派工（HITL）"}


def approve_and_dispatch(workorder_id: str, supervisor: str, *, decision: str = "pending",
                         inventory_ok: bool = True, comment: str = "") -> dict:
    """主管审批并派工。decision!='approved' 或库存阻断时保持待审批。"""
    perm = require_permission(supervisor, "approve_dispatch")
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"]}
    wo = get_workorder(workorder_id)
    if not wo:
        return {"ok": False, "reason": "WORKORDER_NOT_FOUND"}
    cur = wo["status"]
    if cur != "待审批":
        return {"ok": False, "reason": "ILLEGAL_STATE", "status": cur}

    if decision != "approved":
        log_state_change(workorder_id, cur, cur, supervisor, "APPROVAL_REJECTED",
                         {"decision": decision, "comment": comment})
        return {"ok": False, "reason": "NOT_APPROVED", "status": cur,
                "note": "未确认不得派工/扣减/调拨"}
    if not inventory_ok:
        log_state_change(workorder_id, cur, cur, supervisor, "APPROVAL_BLOCKED_BY_ERP",
                         {"decision": decision, "reason": "ERP库存未知或短缺"})
        return {"ok": False, "reason": "ERP_BLOCKED", "status": cur,
                "note": "ERP 异常/缺件时不得假定库存充足，派工阻断"}

    recs = (wo.get("dispatch") or {}).get("recommendations", {}).get("candidates", [])
    if not recs:
        return {"ok": False, "reason": "NO_RECOMMENDATION"}
    top = recs[0]
    if require_skill_from(wo) not in top["skills"]:
        return {"ok": False, "reason": "QUALIFICATION_MISMATCH", "candidate": top["id"]}

    tr = transition(workorder_id, "已派工", supervisor, event="APPROVAL_DISPATCH",
                    detail={"decision": decision, "assignee_id": top["id"], "comment": comment})
    if not tr["ok"]:
        return tr
    wo = get_workorder(workorder_id)
    wo["dispatch"].update({
        "status": "DISPATCHED", "approver": supervisor, "approved_at": now_iso(),
        "decision": decision, "assignee_id": top["id"], "assignee_name": top["name"],
        "score": top["score"], "comment": comment,
    })
    update_workorder(wo)
    return {"ok": True, "workorder_id": workorder_id, "status": "已派工",
            "assignee": {"id": top["id"], "name": top["name"], "score": top["score"]},
            "approval": {"approver": supervisor, "decision": decision, "at": wo["dispatch"]["approved_at"]},
            "data_status": MOCK}
