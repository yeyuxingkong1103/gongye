"""工单状态机（工单03-4）：派工状态流转 + 专家审核门 + 知识沉淀。

状态流转：created → dispatched → accepted → in_progress → completed → verified → archived
  - high_risk 或 confidence<0.85 的工单，verified → archived 前必须通过专家审核（expert gate）。
  - needs_human_review 的工单在 dispatched 后直接进入 human_review，不自动推进。
"""
from __future__ import annotations

from industrial_diag.workorder.schema import (
    STATUS_ACCEPTED,
    STATUS_ARCHIVED,
    STATUS_COMPLETED,
    STATUS_CREATED,
    STATUS_DISPATCHED,
    STATUS_HUMAN_REVIEW,
    STATUS_IN_PROGRESS,
    STATUS_VERIFIED,
    WorkOrder,
    _now,
)

# 合法状态迁移表
TRANSITIONS: dict[str, set[str]] = {
    STATUS_CREATED: {STATUS_DISPATCHED, STATUS_HUMAN_REVIEW},
    STATUS_DISPATCHED: {STATUS_ACCEPTED, STATUS_HUMAN_REVIEW},
    STATUS_ACCEPTED: {STATUS_IN_PROGRESS},
    STATUS_IN_PROGRESS: {STATUS_COMPLETED},
    STATUS_COMPLETED: {STATUS_VERIFIED},
    STATUS_VERIFIED: {STATUS_ARCHIVED},
    STATUS_HUMAN_REVIEW: {STATUS_DISPATCHED, STATUS_ACCEPTED, STATUS_ARCHIVED},
    STATUS_ARCHIVED: set(),
}

EXPERT_REVIEW_CONFIDENCE_THRESHOLD = 0.85


def can_transition(wo: WorkOrder, to_status: str) -> tuple[bool, str]:
    allowed = TRANSITIONS.get(wo.status, set())
    if to_status not in allowed:
        return False, f"非法状态迁移: {wo.status} → {to_status}（允许: {sorted(allowed) or '终态'}）"
    return True, ""


def requires_expert_review(wo: WorkOrder) -> bool:
    """高风险或低置信度工单需专家审核门。"""
    conf = wo.diagnosis_confidence or 0.0
    return bool(wo.high_risk) or conf < EXPERT_REVIEW_CONFIDENCE_THRESHOLD


def advance(wo: WorkOrder, to_status: str, by: str = "system",
            note: str = "") -> tuple[bool, str]:
    """推进工单状态；返回 (是否成功, 原因)。"""
    ok, reason = can_transition(wo, to_status)
    if not ok:
        return False, reason
    wo.status = to_status
    wo.updated_at = _now()
    wo.timeline.append({"status": to_status, "at": wo.updated_at, "by": by, "note": note})
    return True, ""


def expert_gate(wo: WorkOrder, reviewer: str, approved: bool, comment: str = "") -> tuple[bool, str]:
    """专家审核门：通过后才能归档；拒绝则退回人工复核。"""
    wo.expert_review["reviewer"] = reviewer
    wo.expert_review["comment"] = comment
    if approved:
        wo.expert_review["status"] = "approved"
        wo.updated_at = _now()
        wo.timeline.append({"status": "expert_approved", "at": wo.updated_at,
                            "by": reviewer, "note": comment})
        return True, "专家审核通过"
    wo.expert_review["status"] = "rejected"
    wo.updated_at = _now()
    wo.timeline.append({"status": "expert_rejected", "at": wo.updated_at,
                        "by": reviewer, "note": comment})
    # 退回人工复核
    return advance(wo, STATUS_HUMAN_REVIEW, by=reviewer, note=f"专家驳回: {comment}")


def archive(wo: WorkOrder, by: str = "system") -> tuple[bool, str]:
    """归档前专家审核门校验：需专家审核的工单必须已 approved。"""
    if requires_expert_review(wo) and wo.expert_review.get("status") != "approved":
        return False, "该工单需专家审核，审核未通过前不可归档"
    return advance(wo, STATUS_ARCHIVED, by=by, note="归档并沉淀知识")
