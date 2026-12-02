"""维修结果回填 + 专家审核（全 MOCK）。

- 通过/退回/补充/驳回 四结论；仅"通过"使工单可入知识库。
- 实际根因与 Agent 诊断不一致时标记 root_cause_mismatch。
- 未经专家审核的数据不得进入正式知识库（flywheel 只取 status=已关闭 且 APPROVED）。
"""
from __future__ import annotations

from common.config import MOCK

from schema import now_iso
from security import require_permission
from storage import get_workorder, log_state_change, update_workorder
from eam import transition

DECISION_MAP = {
    "通过": "APPROVED", "pass": "APPROVED", "approved": "APPROVED",
    "退回": "RETURNED", "return": "RETURNED",
    "补充": "SUPPLEMENT", "supplement": "SUPPLEMENT",
    "驳回": "REJECTED", "reject": "REJECTED",
}


def _mismatch(wo: dict, actual_root_cause: str) -> dict:
    candidates = wo.get("fault_classification", {}).get("root_cause", [])
    diagnosed = " ".join(str(c.get("candidate", "")) for c in candidates)
    actual = str(actual_root_cause or "")
    if not actual:
        return {"root_cause_mismatch": False, "reason": "实际根因未填写"}
    overlap = [t for t in ("过流", "IGBT", "缺相", "接触", "欠压", "通信", "掉电", "过载", "模块")
               if t in diagnosed and t in actual]
    mismatch = not overlap and diagnosed not in actual and actual not in diagnosed
    return {"root_cause_mismatch": bool(mismatch),
            "diagnosed_candidates": [c.get("candidate", "") for c in candidates],
            "actual_root_cause": actual, "overlap": overlap}


def submit_repair_result(workorder_id: str, feedback: dict, user: str) -> dict:
    """维修人员回填：已派工→维修中→待审核。"""
    perm = require_permission(user, "submit_repair")
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"]}
    wo = get_workorder(workorder_id)
    if not wo:
        return {"ok": False, "reason": "WORKORDER_NOT_FOUND"}
    if wo["status"] != "已派工":
        return {"ok": False, "reason": "ILLEGAL_STATE", "status": wo["status"]}

    t1 = transition(workorder_id, "维修中", user, event="REPAIR_STARTED",
                    detail={"workorder_id": workorder_id})
    if not t1["ok"]:
        return t1
    t2 = transition(workorder_id, "待审核", user, event="REPAIR_SUBMITTED",
                    detail={"actual_hours": feedback.get("repair_record", {}).get("actual_hours")})
    if not t2["ok"]:
        return t2

    af = feedback.get("actual_fault", {}) or {}
    rr = feedback.get("repair_record", {}) or {}
    actual_cause = str(af.get("confirmed_root_cause", ""))
    mm = _mismatch(wo, actual_cause)
    wo = get_workorder(workorder_id)
    wo["repair_record"] = {
        "actual_fault": af,
        "actual_steps": rr.get("actual_steps", []),
        "actual_spares": rr.get("actual_spares", []),
        "actual_hours": rr.get("actual_hours", 0),
        "trial_run_result": rr.get("trial_run_result", "未填写"),
        "photos": feedback.get("photos", []),
        "test_reports": feedback.get("test_reports", []),
        "technician_feedback": feedback.get("technician_feedback", ""),
        "submitted_by": user, "submitted_at": now_iso(),
        "data_status": MOCK,
    }
    wo["root_cause_check"] = mm
    wo["expert_review"] = {"status": "PENDING", "reviewer": None, "decision": None,
                           "reviewed_at": None, "kb_eligible": False,
                           "root_cause_mismatch": mm["root_cause_mismatch"]}
    update_workorder(wo)
    return {"ok": True, "workorder_id": workorder_id, "status": "待审核",
            "root_cause_check": mm, "data_status": MOCK}


def expert_review(workorder_id: str, reviewer: str, decision: str, comment: str = "") -> dict:
    """专家审核；仅通过可入 KB，其余退回维修中。审批人/时间/结论写日志。"""
    perm = require_permission(reviewer, "review")
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"]}
    norm = DECISION_MAP.get(decision)
    if not norm:
        return {"ok": False, "reason": "INVALID_DECISION", "allowed": list(DECISION_MAP)}
    wo = get_workorder(workorder_id)
    if not wo:
        return {"ok": False, "reason": "WORKORDER_NOT_FOUND"}
    if wo["status"] != "待审核":
        return {"ok": False, "reason": "ILLEGAL_STATE", "status": wo["status"]}

    if norm == "APPROVED":
        tr = transition(workorder_id, "已关闭", reviewer, event="EXPERT_APPROVED",
                        detail={"decision": decision})
        if not tr["ok"]:
            return tr
    else:
        tr = transition(workorder_id, "维修中", reviewer, event="EXPERT_" + norm,
                        detail={"decision": decision, "comment": comment})
        if not tr["ok"]:
            return tr

    reviewed_at = now_iso()
    log_state_change(workorder_id, "待审核", wo["status"], reviewer, "EXPERT_REVIEW_LOG",
                     {"decision": decision, "normalized": norm, "comment": comment,
                      "reviewer": reviewer, "reviewed_at": reviewed_at})
    wo = get_workorder(workorder_id)
    wo["expert_review"] = {
        "status": norm, "decision": decision, "reviewer": reviewer,
        "reviewed_at": reviewed_at, "comment": comment,
        "root_cause_mismatch": (wo.get("root_cause_check") or {}).get("root_cause_mismatch", False),
        "kb_eligible": norm == "APPROVED",
    }
    update_workorder(wo)
    return {"ok": True, "workorder_id": workorder_id, "status": wo["status"],
            "decision": norm, "reviewer": reviewer, "reviewed_at": reviewed_at,
            "kb_eligible": norm == "APPROVED", "data_status": MOCK}
