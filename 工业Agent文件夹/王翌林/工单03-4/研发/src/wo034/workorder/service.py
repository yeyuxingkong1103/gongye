# -*- coding: utf-8 -*-
"""工单应用服务：创建、修改、取消、状态追踪、库存/派工结果回填。"""
from __future__ import annotations

import copy
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.errors import NotFound, PermissionDenied, StateTransitionError
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso
from .constants import STATUS_CREATED, TERMINAL_STATUSES
from .generator import WorkOrderGenerator
from .state_machine import WorkOrderStateMachine


class WorkOrderService:
    """业务门面：所有工单读写都从这里进入，保证审计一致。"""

    def __init__(self, store: LayeredStore, events: Optional[EventBus] = None,
                 rbac: Optional[RBAC] = None) -> None:
        self.store = store
        self.events = events or EventBus(store)
        self.rbac = rbac or RBAC()
        self.generator = WorkOrderGenerator(store, self.events, self.rbac)
        self.sm = WorkOrderStateMachine(store, self.events, self.rbac)

    # ---------------- 创建 / 读取 ----------------
    def create_from_diagnosis(self, diagnosis: Dict, actor: Actor,
                              site_id: str = "", request_id: str = "") -> Dict:
        return self.generator.create(diagnosis, actor, site_id=site_id,
                                     request_id=request_id)

    def preview(self, diagnosis: Dict, site_id: str = "") -> Dict:
        return self.generator.preview(diagnosis, site_id)

    def get(self, workorder_id: str, with_trace: bool = True) -> Dict:
        wo = self.store.mysql.get(workorder_id) or self.store.mysql.get_by_no(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        data = {"workorder": wo.get("payload") or {}, "main": {
            k: wo.get(k) for k in ("workorder_id", "workorder_no", "status", "site_id",
                                   "device_id", "fault_type", "assigned_technician_id",
                                   "estimated_hours", "actual_hours", "urgency_level",
                                   "confidence_score", "revision", "created_at", "updated_at")}}
        if with_trace:
            data["status_history"] = self.store.mysql.status_history(wo["workorder_id"])
            data["approvals"] = self.store.mysql.list_approvals(wo["workorder_id"])
            data["events"] = self.store.mysql.list_events(wo["workorder_id"], limit=200)
        return data

    def list(self, status: str = "", site_id: str = "", limit: int = 50) -> List[Dict]:
        rows = self.store.mysql.list(status=status, site_id=site_id, limit=limit)
        return [{"workorder_id": r["workorder_id"], "workorder_no": r["workorder_no"],
                 "status": r["status"], "site_id": r["site_id"],
                 "device_id": r["device_id"], "fault_code": r["fault_code"],
                 "assigned_technician_id": r["assigned_technician_id"],
                 "confidence_score": r["confidence_score"],
                 "urgency_level": r["urgency_level"], "updated_at": r["updated_at"]}
                for r in rows]

    # ---------------- 修改 / 状态 ----------------
    def modify(self, workorder_id: str, changes: Dict, actor: Actor,
               comment: str = "") -> Dict:
        return self.generator.modify(workorder_id, changes, actor, comment)

    def submit_for_approval(self, workorder_id: str, actor: Actor) -> Dict:
        return self.sm.transition(workorder_id, "submit", actor, "提交主管审批")

    def cancel(self, workorder_id: str, actor: Actor, reason: str = "") -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        if wo["status"] in TERMINAL_STATUSES:
            raise StateTransitionError(f"工单已处于终态 {wo['status']}")
        return self.sm.transition(workorder_id, "cancel", actor, reason or "工单取消")

    def start_repair(self, workorder_id: str, actor: Actor) -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        assigned = wo.get("assigned_technician_id") or ""
        if actor.role == "technician" and assigned and actor.user_id != assigned:
            raise PermissionDenied(
                f"工单已派给 {assigned}，{actor.user_id} 不得操作",
                details={"assigned": assigned, "actor": actor.user_id})
        return self.sm.transition(workorder_id, "start", actor, "维修人员到场开工")

    def transition(self, workorder_id: str, action: str, actor: Actor, comment: str = "",
                   payload: Optional[Dict] = None,
                   extra_fields: Optional[Dict] = None) -> Dict:
        return self.sm.transition(workorder_id, action, actor, comment,
                                  payload=payload, extra_fields=extra_fields)

    # ---------------- 回填 ----------------
    def update_payload(self, workorder_id: str, patch: Dict, actor: Actor,
                       action: str = "update", comment: str = "") -> Dict:
        """合并 JSON 全量文档并追加版本快照（不改变状态）。"""
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        full = copy.deepcopy(wo.get("payload") or {})
        before = {key: copy.deepcopy(full.get(key)) for key in patch}
        full.update(copy.deepcopy(patch))
        full["updated_at"] = now_iso()
        updated = self.store.mysql.update(workorder_id, {
            "payload_json": full, "updated_at": full["updated_at"]})
        self.store.mysql.append_status_log(
            workorder_id, wo["status"], wo["status"], action, actor.user_id, actor.role,
            comment, {"before": before, "after": patch})
        self.store.mongo.insert("workorder_docs", {
            "workorder_id": workorder_id, "workorder_no": wo["workorder_no"],
            "revision": int(wo.get("revision") or 1) + 1, "status": wo["status"],
            "document": full, "created_at": now_iso()})
        return {"workorder": updated, "patched": sorted(patch.keys())}

    def fill_spare_result(self, workorder_id: str, spare_results: List[Dict],
                          transfer_drafts: List[Dict], actor: Actor) -> Dict:
        """把 ERP 库存查询结果回填到 required_spares，并挂接调拨草稿。"""
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        full = copy.deepcopy(wo.get("payload") or {})
        by_part = {item["part_no"]: item for item in spare_results}
        for spare in full.get("required_spares") or []:
            result = by_part.get(spare["part_no"])
            if not result:
                continue
            spare.update({
                "local_stock": result.get("local_stock"),
                "safety_stock": result.get("safety_stock"),
                "is_shortage": result.get("is_shortage"),
                "bin_location": result.get("bin_location"),
                "cross_warehouse": result.get("cross_warehouse", []),
                "stock_status": result.get("stock_status", "UNKNOWN"),
                "stock_data_status": result.get("stock_data_status", "UNKNOWN"),
                "source": result.get("source", "ERP-MOCK"),
                "queried_at": result.get("queried_at"),
            })
        unknown = [r["part_no"] for r in spare_results
                   if r.get("stock_data_status") == "UNKNOWN"]
        shortage = [r["part_no"] for r in spare_results if r.get("is_shortage") is True]
        patch = {
            "required_spares": full["required_spares"],
            "spare_check": {
                "checked_at": now_iso(),
                "unknown_parts": unknown,
                "shortage_parts": shortage,
                "transfer_drafts": transfer_drafts,
                "dispatch_blocked": bool(unknown) or bool(shortage),
                "block_reasons": (["库存状态未知"] if unknown else []) +
                (["本地缺件"] if shortage else []),
            },
        }
        result = self.update_payload(workorder_id, patch, actor, "erp_inventory_fillback",
                                     "ERP 库存查询结果回填")
        self.store.mongo.insert("erp_inventory_logs", {
            "workorder_id": workorder_id, "results": spare_results,
            "transfer_drafts": transfer_drafts, "created_at": now_iso()})
        self.events.emit("erp.inventory_queried", workorder_id,
                         {"parts": [r["part_no"] for r in spare_results],
                          "unknown": unknown, "shortage": shortage})
        return result

    def fill_dispatch(self, workorder_id: str, dispatch: Dict, actor: Actor) -> Dict:
        do = copy.deepcopy(dispatch)
        result = self.update_payload(workorder_id, {
            "dispatch": do,
            "audit": {**((self.store.mysql.get(workorder_id) or {}).get("payload") or {}).get("audit", {}),
                      "last_dispatch_plan_at": now_iso()},
        }, actor, "dispatch_recommend", "生成派工推荐名单")
        return result

    # ---------------- 指标 ----------------
    def metrics(self) -> Dict:
        stats = self.store.mysql.stats()
        statuses: Dict[str, int] = {}
        for row in self.store.mysql.list(limit=1000):
            statuses[row["status"]] = statuses.get(row["status"], 0) + 1
        return {"storage": stats, "status_counts": statuses,
                "confidence_threshold": CONFIG.CONFIDENCE_THRESHOLD,
                "status_start": STATUS_CREATED}
