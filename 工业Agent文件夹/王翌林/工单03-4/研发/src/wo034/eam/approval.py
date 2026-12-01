# -*- coding: utf-8 -*-
"""HITL 审批：EAM 建单/派工写操作必须由维修主管确认。

留痕内容：审批人、角色、时间、结论、意见、被审批的推荐名单。
审批通过后签发一次性 token，MCP 写工具校验 token 后才允许执行。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from ..common.errors import ApprovalRequired, NotFound, PermissionDenied
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso, sha1_text

TOKEN_TTL_S = 1800


class ApprovalService:
    """主管审批服务。"""

    def __init__(self, store: LayeredStore, events: Optional[EventBus] = None,
                 rbac: Optional[RBAC] = None) -> None:
        self.store = store
        self.events = events or EventBus(store)
        self.rbac = rbac or RBAC()

    def request(self, workorder_id: str, action: str, actor: Actor,
                payload: Optional[Dict] = None) -> Dict:
        approval_id = f"AP-{sha1_text(workorder_id + action + now_iso())[:12].upper()}"
        record = {
            "approval_id": approval_id, "workorder_id": workorder_id, "action": action,
            "status": "PENDING", "requested_by": actor.user_id, "approver": None,
            "role": None, "comment": "", "created_at": now_iso(), "decided_at": None,
            "payload_json": payload or {},
        }
        self.store.mysql.add_approval(record)
        wo = self.store.mysql.get(workorder_id) or {}
        self.store.mysql.append_status_log(
            workorder_id, wo.get("status", ""), wo.get("status", ""),
            f"approval_request:{action}", actor.user_id, actor.role,
            "提交主管审批", payload or {})
        self.store.redis.push("approval_queue", {
            "approval_id": approval_id, "workorder_id": workorder_id,
            "action": action, "queued_at": now_iso()}, dedup_key=approval_id)
        self.events.emit("workorder.approval_requested", workorder_id,
                         {"approval_id": approval_id, "action": action,
                          "requested_by": actor.user_id}, actor=actor.user_id)
        result = self.store.mysql.get_approval(approval_id) or record
        return result

    def decide(self, approval_id: str, approver: Actor, approved: bool,
               comment: str = "") -> Dict:
        approval = self.store.mysql.get_approval(approval_id)
        if not approval:
            raise NotFound(f"审批单不存在: {approval_id}")
        if approval["status"] != "PENDING":
            raise PermissionDenied(f"审批单已处理: {approval['status']}")
        wo = self.store.mysql.get(approval["workorder_id"])
        if not wo:
            raise NotFound("审批关联工单不存在")
        self.rbac.check(approver, "workorder.approve", site=wo.get("site_id", ""))
        status = "APPROVED" if approved else "REJECTED"
        updated = self.store.mysql.update_approval(approval_id, {
            "status": status, "approver": approver.user_id, "role": approver.role,
            "comment": comment, "decided_at": now_iso(),
            "payload_json": {**(approval.get("payload") or {}),
                             "decision": status, "comment": comment},
        })
        self.store.mysql.append_status_log(
            approval["workorder_id"], wo["status"], wo["status"],
            f"approval_{status.lower()}", approver.user_id, approver.role, comment,
            {"approval_id": approval_id, "action": approval["action"]})
        self.store.mongo.insert("approvals", {**updated, "created_at": now_iso()})
        self.events.emit("workorder.approved" if approved else "workorder.rejected",
                         approval["workorder_id"],
                         {"approval_id": approval_id, "approver": approver.user_id,
                          "comment": comment, "action": approval["action"]},
                         actor=approver.user_id)
        return updated

    def issue_token(self, approval_id: str) -> Dict:
        approval = self.store.mysql.get_approval(approval_id)
        if not approval or approval["status"] != "APPROVED":
            raise ApprovalRequired("审批未通过，不能签发执行令牌")
        token = f"AT-{sha1_text(approval_id + now_iso())[:24].upper()}"
        payload = {"token": token, "approval_id": approval_id,
                   "workorder_id": approval["workorder_id"],
                   "action": approval["action"], "approver": approval["approver"],
                   "issued_at": now_iso()}
        self.store.redis.set(f"approval_token:{token}", payload, TOKEN_TTL_S)
        return payload

    def verify_token(self, token: str, workorder_id: str = "",
                     action: str = "") -> Dict:
        if not token:
            raise ApprovalRequired("写操作缺少审批令牌（requiresApproval=true）")
        payload = self.store.redis.get(f"approval_token:{token}")
        if not payload:
            raise ApprovalRequired("审批令牌无效或已过期", details={"token": token[:12]})
        if workorder_id and payload.get("workorder_id") != workorder_id:
            raise ApprovalRequired("审批令牌与工单不匹配")
        if action and payload.get("action") != action:
            raise ApprovalRequired(f"审批令牌动作不匹配：需要 {action}")
        return payload

    def pending(self, limit: int = 50) -> List[Dict]:
        rows = []
        for wo in self.store.mysql.list(limit=200):
            for item in self.store.mysql.list_approvals(wo["workorder_id"]):
                if item.get("status") == "PENDING":
                    rows.append(item)
        return rows[:limit]

    def get(self, approval_id: str) -> Optional[Dict]:
        return self.store.mysql.get_approval(approval_id)
