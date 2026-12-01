# -*- coding: utf-8 -*-
"""维修结果反馈与专家审核工作流。

约束：
- 只有「维修中」工单可提交反馈；
- 技师只能提交自己名下工单；
- 专家审核支持 通过/退回/补充/驳回，全部留痕；
- 未审核通过的数据不得进入知识库（由知识流水线二次校验）。
"""
from __future__ import annotations

from typing import Dict, Optional

from ..common.errors import NotFound, PermissionDenied, StateTransitionError, ValidationError
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso
from ..workorder.constants import (STATUS_CLOSED, STATUS_IN_REPAIR,
                                   STATUS_PENDING_REVIEW, STATUS_RETURNED)
from ..workorder.service import WorkOrderService
from .models import FeedbackValidator

REVIEW_ACTIONS = {"PASS": "APPROVED", "RETURN": "RETURNED",
                  "SUPPLEMENT": "SUPPLEMENT", "REJECT": "REJECTED"}


class FeedbackService:
    """反馈提交与专家审核。"""

    def __init__(self, store: LayeredStore, workorder_service: WorkOrderService,
                 events: Optional[EventBus] = None, rbac: Optional[RBAC] = None) -> None:
        self.store = store
        self.wo = workorder_service
        self.events = events or EventBus(store)
        self.rbac = rbac or RBAC()
        self.validator = FeedbackValidator()

    def submit(self, workorder_id: str, feedback: Dict, actor: Actor) -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        self.rbac.check(actor, "workorder.feedback", site=wo.get("site_id", ""))
        if actor.role == "technician" and wo.get("assigned_technician_id") != actor.user_id:
            raise PermissionDenied(
                f"工单分配给 {wo.get('assigned_technician_id')}，{actor.user_id} 不得提交",
                details={"assigned": wo.get("assigned_technician_id")})
        if wo["status"] != STATUS_IN_REPAIR:
            raise StateTransitionError(
                f"状态 {wo['status']} 不允许提交反馈，需先开工（维修中）",
                details={"expected": STATUS_IN_REPAIR})
        ok, errors = self.validator.validate(feedback)
        if not ok:
            raise ValidationError("维修反馈校验失败", details={"errors": errors[:8]})
        data = self.validator.normalize(feedback, wo, actor.user_id)
        result = self.wo.transition(workorder_id, "submit_feedback", actor,
                                    "维修完成，提交专家审核",
                                    payload={"feedback": data})
        self.wo.update_payload(workorder_id, {
            "feedback": data,
            "knowledge": {"status": "PENDING_EXPERT_REVIEW", "version": None},
        }, actor, "feedback_submitted", "维修反馈已归档")
        self.store.mongo.insert("feedback", {"workorder_id": workorder_id, **data,
                                             "created_at": now_iso()})
        return {"workorder_id": workorder_id, "feedback": data,
                "status": result["to_status"], "transition": result,
                "mismatch": data["diagnosis_consistency"]["mismatch"]}

    def review(self, workorder_id: str, action: str, actor: Actor,
               comment: str = "") -> Dict:
        action = (action or "").upper()
        if action not in REVIEW_ACTIONS:
            raise ValidationError(f"非法审核动作: {action}",
                                  details={"allowed": sorted(REVIEW_ACTIONS)})
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        self.rbac.check(actor, "workorder.review", site=wo.get("site_id", ""))
        if wo["status"] != STATUS_PENDING_REVIEW:
            raise StateTransitionError(
                f"状态 {wo['status']} 不在待审核，无法审核",
                details={"expected": STATUS_PENDING_REVIEW})
        payload = wo.get("payload") or {}
        feedback = payload.get("feedback") or {}
        if not feedback:
            raise StateTransitionError("工单缺少维修反馈，无法审核")
        review_status = REVIEW_ACTIONS[action]
        feedback["expert_review"] = {
            "status": review_status, "reviewer": actor.user_id, "role": actor.role,
            "comment": comment, "reviewed_at": now_iso(),
            "mismatch": (feedback.get("diagnosis_consistency") or {}).get("mismatch"),
        }
        review = feedback["expert_review"]
        knowledge_status = "ELIGIBLE" if action == "PASS" else "BLOCKED"
        self.wo.update_payload(workorder_id, {
            "feedback": feedback,
            "knowledge": {"status": knowledge_status, "version": None,
                          "eligible_at": now_iso() if action == "PASS" else None},
        }, actor, f"expert_review_{action}", comment)
        self.store.mongo.insert("feedback_reviews", {
            "workorder_id": workorder_id, "action": action, "review": review,
            "created_at": now_iso()})
        transition = None
        if action in ("PASS", "RETURN", "REJECT"):
            target_action = "close" if action == "PASS" else "reject"
            transition = self.wo.transition(workorder_id, target_action, actor, comment,
                                            payload={"review": review})
        self.events.emit("workorder.reviewed", workorder_id, {
            "action": action, "review_status": review_status,
            "reviewer": actor.user_id, "comment": comment}, actor=actor.user_id)
        final = self.store.mysql.get(workorder_id)
        return {"workorder_id": workorder_id, "action": action, "review": review,
                "status": final["status"] if final else wo["status"],
                "transition": transition,
                "knowledge_eligible": action == "PASS",
                "mismatch": review.get("mismatch")}

    def get_feedback(self, workorder_id: str) -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        return (wo.get("payload") or {}).get("feedback") or {}

    def pending_reviews(self, limit: int = 50) -> list:
        rows = self.store.mysql.list(status=STATUS_PENDING_REVIEW, limit=limit)
        return [{"workorder_id": r["workorder_id"], "workorder_no": r["workorder_no"],
                 "site_id": r["site_id"], "device_id": r["device_id"],
                 "fault_code": r["fault_code"]} for r in rows]

    def stats(self) -> Dict:
        return {"pending_review": len(self.store.mysql.list(status=STATUS_PENDING_REVIEW)),
                "returned": len(self.store.mysql.list(status=STATUS_RETURNED)),
                "closed": len(self.store.mysql.list(status=STATUS_CLOSED))}
