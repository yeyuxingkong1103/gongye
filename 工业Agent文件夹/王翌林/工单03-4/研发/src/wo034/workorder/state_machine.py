# -*- coding: utf-8 -*-
"""显式工单状态机：每次流转同时写 MySQL + MongoDB，并触发领域事件。

状态：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭
异常分支：已退回（审批驳回/审核退回）、已取消
"""
from __future__ import annotations

import copy
from typing import Dict, Optional

from ..common.errors import NotFound, StateTransitionError
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso
from .constants import (ACTION_EVENT, ACTION_PERMISSION, ALL_STATUSES, TRANSITIONS,
                        STATUS_CLOSED, STATUS_DISPATCHED)


class WorkOrderStateMachine:
    """唯一允许修改工单状态的入口。"""

    def __init__(self, store: LayeredStore, events: EventBus,
                 rbac: Optional[RBAC] = None) -> None:
        self.store = store
        self.events = events
        self.rbac = rbac or RBAC()

    def allowed_actions(self, status: str) -> Dict[str, str]:
        return dict(TRANSITIONS.get(status, {}))

    def transition(self, workorder_id: str, action: str, actor: Actor,
                   comment: str = "", payload: Optional[Dict] = None,
                   extra_fields: Optional[Dict] = None) -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        current = wo["status"]
        targets = TRANSITIONS.get(current, {})
        if action not in targets:
            raise StateTransitionError(
                f"状态 {current} 不允许动作 {action}",
                details={"workorder_id": workorder_id, "status": current,
                         "allowed": sorted(targets.keys()), "all_statuses": ALL_STATUSES})
        permission = ACTION_PERMISSION.get(action, "workorder.read")
        actions = list(permission) if isinstance(permission, (list, tuple)) else [permission]
        self.rbac.check_any(actor, actions, site=wo.get("site_id", ""))
        to_status = targets[action]
        full = copy.deepcopy(wo.get("payload") or {})
        full["status"] = to_status
        full["updated_at"] = now_iso()
        if extra_fields:
            full.update(extra_fields)
        if payload:
            full.setdefault("audit", {}).setdefault("transition_payloads", {})
            full["audit"]["transition_payloads"][action] = payload
        fields = {"status": to_status, "payload_json": full, "updated_at": full["updated_at"]}
        for key in ("assigned_technician_id", "assigned_technician_name",
                    "actual_hours", "urgency_level"):
            if extra_fields and key in extra_fields:
                fields[key] = extra_fields[key]
        updated = self.store.mysql.update(workorder_id, fields)
        self.store.mysql.append_status_log(
            workorder_id, current, to_status, action, actor.user_id, actor.role,
            comment, payload or {})
        self.store.mongo.insert("state_logs", {
            "workorder_id": workorder_id, "from_status": current, "to_status": to_status,
            "action": action, "operator": actor.user_id, "role": actor.role,
            "comment": comment, "created_at": now_iso(), "payload": payload or {},
        })
        self.store.mongo.insert("workorder_docs", {
            "workorder_id": workorder_id, "workorder_no": wo["workorder_no"],
            "revision": int(wo.get("revision") or 1) + 1,
            "status": to_status, "document": full, "created_at": now_iso(),
        })
        self.store.redis.set(f"workorder:{workorder_id}:status",
                             {"status": to_status, "updated_at": now_iso()})
        event = self.events.emit(ACTION_EVENT.get(action, "workorder.status_changed"),
                                 workorder_id, {"from": current, "to": to_status,
                                                "action": action, "comment": comment},
                                 actor=actor.user_id)
        if to_status == STATUS_DISPATCHED:
            self.store.redis.push("dispatch_queue", {
                "workorder_id": workorder_id, "site_id": wo.get("site_id"),
                "technician_id": (extra_fields or {}).get("assigned_technician_id"),
                "queued_at": now_iso()}, dedup_key=workorder_id)
        return {"workorder": updated, "from_status": current, "to_status": to_status,
                "action": action, "event": event,
                "terminal": to_status == STATUS_CLOSED}
