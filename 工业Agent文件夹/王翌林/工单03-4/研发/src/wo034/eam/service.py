# -*- coding: utf-8 -*-
"""EAM 派工编排：库存预检 -> 资质过滤评分 -> 主管审批 -> 建单派工 -> 状态流转。"""
from __future__ import annotations

from typing import Dict, Optional

from ..common.config import CONFIG
from ..common.errors import (ApprovalRequired, NotFound, PermissionDenied,
                             StateTransitionError, WorkOrderBlocked)
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso
from ..erp.spare_tool import SpareInventoryTool
from ..workorder.constants import STATUS_CREATED, STATUS_PENDING_APPROVAL
from ..workorder.service import WorkOrderService
from .approval import ApprovalService
from .client import EamClient
from .matching import TechnicianMatcher


class DispatchService:
    """智能派工服务（主管审批为核心的一票否决环节）。"""

    def __init__(self, store: LayeredStore, workorder_service: WorkOrderService,
                 erp_tool: SpareInventoryTool, events: Optional[EventBus] = None,
                 rbac: Optional[RBAC] = None) -> None:
        self.store = store
        self.wo = workorder_service
        self.erp = erp_tool
        self.events = events or EventBus(store)
        self.rbac = rbac or RBAC()
        self.matcher = TechnicianMatcher()
        self.client = EamClient(store=store)
        self.approvals = ApprovalService(store, self.events, self.rbac)

    # ---------------- 推荐 ----------------
    def recommend(self, workorder_id: str, actor: Actor) -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        payload = wo.get("payload") or {}
        self.rbac.check(actor, "workorder.dispatch", site=wo.get("site_id", ""))
        if wo["status"] not in (STATUS_CREATED, STATUS_PENDING_APPROVAL):
            raise StateTransitionError(
                f"状态 {wo['status']} 不允许派工推荐",
                details={"allowed_statuses": [STATUS_CREATED, STATUS_PENDING_APPROVAL]})

        block_reasons = self._precheck(payload)
        techs = self.client.query_technicians(site=wo.get("site_id", ""))
        matched = self.matcher.recommend(wo, techs)
        if block_reasons:
            return {"blocked": True, "block_reasons": block_reasons,
                    "recommendations": matched["recommendations"],
                    "excluded": matched["excluded"], "approval": None,
                    "workorder_id": workorder_id,
                    "note": "库存未知/缺件或低置信度时仅展示候选，不生成派工审批，禁止派工"}
        if not matched["recommendations"]:
            raise WorkOrderBlocked("无满足资质的可派工人员",
                                   details={"excluded": matched["excluded"]})

        pending = [a for a in self.store.mysql.list_approvals(workorder_id)
                   if a.get("status") == "PENDING"]
        approval = pending[-1] if pending else self.approvals.request(
            workorder_id, "create_and_dispatch", actor,
            {"recommendations": matched["recommendations"],
             "spare_check": payload.get("spare_check", {})})
        dispatch = {
            "strategy": "manual_confirm",
            "status": "RECOMMENDED",
            "approval_id": approval["approval_id"],
            "recommended_technician_id": matched["recommended_technician_id"],
            "recommendations": matched["recommendations"],
            "excluded": matched["excluded"],
            "weights": matched["weights"],
            "required_cert": matched["required_cert"],
            "policy": "先资质硬过滤，再加权评分 0.4S+0.3E+0.2W+0.1L",
            "requested_at": now_iso(),
            "data_status": "MOCK",
        }
        self.wo.fill_dispatch(workorder_id, dispatch, actor)
        if wo["status"] == STATUS_CREATED:
            self.wo.submit_for_approval(workorder_id, actor)
        return {"blocked": False, "workorder_id": workorder_id,
                "dispatch": dispatch, "approval": approval,
                "recommendations": matched["recommendations"],
                "excluded": matched["excluded"],
                "requires_human_approval": True}

    def _precheck(self, payload: Dict) -> list:
        reasons = []
        spare_check = payload.get("spare_check") or {}
        if not spare_check:
            reasons.append("尚未完成 ERP 库存查询，禁止派工")
        else:
            if spare_check.get("unknown_parts"):
                reasons.append(f"库存状态未知：{spare_check['unknown_parts']}")
            if spare_check.get("shortage_parts"):
                reasons.append(f"本地缺件：{spare_check['shortage_parts']}，需调拨/等待到货")
        confidence = float(payload.get("confidence_score") or 0)
        if confidence < CONFIG.CONFIDENCE_THRESHOLD:
            reasons.append(f"诊断置信度 {confidence:.2f} < {CONFIG.CONFIDENCE_THRESHOLD}，需专家人工确认")
        return reasons

    # ---------------- 审批后派工 ----------------
    def approve_and_dispatch(self, workorder_id: str, approval_id: str, actor: Actor,
                             technician_id: str = "", comment: str = "") -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        self.rbac.check(actor, "workorder.dispatch", site=wo.get("site_id", ""))
        approval = self.approvals.get(approval_id)
        if not approval or approval.get("workorder_id") != workorder_id:
            raise ApprovalRequired("派工审批单不存在或与工单不匹配",
                                   details={"approval_id": approval_id})
        if approval.get("status") not in ("PENDING", "APPROVED"):
            raise ApprovalRequired(f"审批单状态 {approval.get('status')}，不可派工")
        if wo["status"] != STATUS_PENDING_APPROVAL:
            raise StateTransitionError(f"工单状态 {wo['status']} 不在待审批，无法派工")
        payload = wo.get("payload") or {}
        reasons = self._precheck(payload)
        if reasons:
            raise WorkOrderBlocked("派工前置校验未通过", details={"reasons": reasons})

        dispatch_plan = payload.get("dispatch") or {}
        recommendations = dispatch_plan.get("recommendations") or []
        chosen_id = technician_id or dispatch_plan.get("recommended_technician_id")
        chosen = next((r for r in recommendations if r["technician_id"] == chosen_id), None)
        if not chosen:
            raise PermissionDenied(
                f"人员 {chosen_id} 不在资质合格的推荐名单中，禁止派工",
                details={"recommended": [r["technician_id"] for r in recommendations]})
        tech = self.client.backend.get_technician(chosen_id)
        if not tech or not tech.get("on_duty", True):
            raise PermissionDenied(f"{chosen_id} 不在排班，禁止派工")

        eam_result = self.client.create_and_dispatch(wo, tech, approval)
        decided = approval if approval.get("status") == "APPROVED" else \
            self.approvals.decide(approval_id, actor, True, comment or "同意派工")
        token = self.approvals.issue_token(approval_id)
        transition = self.wo.transition(
            workorder_id, "approve", actor, comment or "主管确认派工",
            payload={"approval_id": approval_id, "technician_id": chosen_id,
                     "eam_workorder_no": eam_result["eam_workorder_no"]},
            extra_fields={"assigned_technician_id": chosen_id,
                          "assigned_technician_name": chosen.get("name")})
        updated_dispatch = {
            **dispatch_plan, "status": "ASSIGNED",
            "assigned_technician_id": chosen_id, "assigned_technician_name": chosen.get("name"),
            "score": chosen.get("score"), "match_reason": chosen.get("match_reason"),
            "eam_workorder_no": eam_result["eam_workorder_no"],
            "approved_by": actor.user_id, "approved_at": now_iso(),
            "approval_id": approval_id, "approval_conclusion": decided.get("status"),
            "approval_token": token["token"],
            "planned_start": eam_result["request"]["planned_start"],
            "data_status": "MOCK",
        }
        self.wo.fill_dispatch(workorder_id, updated_dispatch, actor)
        self.client.sync_status(eam_result["eam_workorder_no"], "ASSIGNED", workorder_id)
        self.events.emit("workorder.dispatched", workorder_id, {
            "technician_id": chosen_id, "eam_workorder_no": eam_result["eam_workorder_no"],
            "approval_id": approval_id, "approver": actor.user_id}, actor=actor.user_id)
        return {"workorder_id": workorder_id,
                "workorder": self.store.mysql.get(workorder_id),
                "approval": decided, "token": token, "eam": eam_result,
                "transition": transition, "dispatch": updated_dispatch}

    def reject_dispatch(self, workorder_id: str, approval_id: str, actor: Actor,
                        comment: str = "") -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        decided = self.approvals.decide(approval_id, actor, False, comment or "驳回派工")
        transition = self.wo.transition(workorder_id, "reject", actor,
                                        comment or "主管驳回派工")
        payload = wo.get("payload") or {}
        dispatch = {**(payload.get("dispatch") or {}), "status": "REJECTED",
                    "approval_id": approval_id, "approved_by": actor.user_id,
                    "approved_at": now_iso(), "reject_reason": comment}
        self.wo.fill_dispatch(workorder_id, dispatch, actor)
        return {"workorder_id": workorder_id, "approval": decided,
                "transition": transition, "dispatch": dispatch}

    # ---------------- 观测 ----------------
    def metrics(self) -> Dict:
        approvals = [a for w in self.store.mysql.list(limit=200)
                     for a in self.store.mysql.list_approvals(w["workorder_id"])]
        total = len(approvals)
        blocked = sum(1 for a in approvals if a.get("status") == "REJECTED")
        return {
            "approval_total": total,
            "approval_rejected": blocked,
            "approval_intercept_rate": round(blocked / total, 4) if total else 0.0,
            "pending": sum(1 for a in approvals if a.get("status") == "PENDING"),
            "weights": self.matcher.weights,
            "technicians": self.client.stats(),
        }
