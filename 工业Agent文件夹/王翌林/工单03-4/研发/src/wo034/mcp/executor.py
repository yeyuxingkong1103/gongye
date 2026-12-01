# -*- coding: utf-8 -*-
"""MCP 工具执行器：把工具名映射到业务服务（ERP/EAM/SCADA/知识）。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..common.errors import NotFound, WoError
from ..common.rbac import Actor
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso
from ..eam.service import DispatchService
from ..erp.spare_tool import SpareInventoryTool
from ..knowledge.pipeline import KnowledgePipeline
from ..workorder.service import WorkOrderService

SCADA_POINTS = {
    "err04_overheat": [
        {"metric": "DP_INVERTER_01_TEMP", "value": 88.0, "unit": "℃", "quality": "GOOD",
         "threshold": ">85℃ 预警"},
        {"metric": "DP_INVERTER_01_DC_VOLT", "value": 612.4, "unit": "V", "quality": "GOOD",
         "threshold": "486~594V"},
        {"metric": "DP_INVERTER_01_CURRENT", "value": 41.8, "unit": "A", "quality": "GOOD",
         "threshold": "额定 35A"},
    ],
    "normal": [
        {"metric": "DP_INVERTER_01_TEMP", "value": 62.0, "unit": "℃", "quality": "GOOD"},
        {"metric": "DP_INVERTER_01_DC_VOLT", "value": 540.0, "unit": "V", "quality": "GOOD"},
    ],
    "stale": [
        {"metric": "DP_INVERTER_01_TEMP", "value": 70.0, "unit": "℃", "quality": "STALE"},
    ],
}


class ToolExecutor:
    """所有 MCP 工具的真实实现。"""

    def __init__(self, store: LayeredStore, workorder_service: WorkOrderService,
                 erp_tool: SpareInventoryTool, dispatch: DispatchService,
                 knowledge: Optional[KnowledgePipeline] = None) -> None:
        self.store = store
        self.wo = workorder_service
        self.erp = erp_tool
        self.dispatch = dispatch
        self.knowledge = knowledge

    async def execute(self, name: str, args: Dict, actor: Actor) -> Dict:
        handler = {
            "scada.query_points": self.scada_query_points,
            "erp.query_spare_inventory": self.erp_query,
            "erp.commit_transfer": self.erp_commit_transfer,
            "eam.create_and_dispatch": self.eam_create,
            "eam.update_workorder_status": self.eam_update_status,
            "knowledge.publish_case": self.knowledge_publish,
        }.get(name)
        if handler is None:
            raise NotFound(f"未知工具: {name}")
        return await handler(args, actor)

    async def scada_query_points(self, args: Dict, actor: Actor) -> Dict:
        scenario = args.get("scenario", "err04_overheat")
        points = SCADA_POINTS.get(scenario, SCADA_POINTS["normal"])
        return {"device_id": args["device_id"], "scenario": scenario,
                "points": points, "data_status": "MOCK",
                "source": "Scada-LTS-MOCK", "fetched_at": now_iso()}

    async def erp_query(self, args: Dict, actor: Actor) -> Dict:
        return await self.erp.query_spare_inventory(
            args["part_no"], args["site_id"], int(args.get("quantity", 1)),
            args.get("workorder_id", ""))

    async def erp_commit_transfer(self, args: Dict, actor: Actor) -> Dict:
        workorder_id = args["workorder_id"]
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        payload = wo.get("payload") or {}
        drafts = (payload.get("spare_check") or {}).get("transfer_drafts") or []
        draft = next((d for d in drafts if d.get("draft_id") == args["draft_id"]), None)
        if not draft:
            raise NotFound(f"调拨草稿不存在: {args['draft_id']}")
        action = args.get("action", "submit_transfer")
        updated = dict(draft)
        updated.update({"status": "SUBMITTED" if action == "submit_transfer" else "DEDUCTED",
                        "submitted": True, "submitted_by": actor.user_id,
                        "submitted_at": now_iso(),
                        "note": "已凭主管审批令牌执行（Mock，不产生真实库存变更）"})
        drafts = [updated if d.get("draft_id") == draft["draft_id"] else d for d in drafts]
        self.wo.update_payload(workorder_id, {
            "spare_check": {**payload.get("spare_check", {}), "transfer_drafts": drafts}},
            actor, "erp_transfer_submitted", f"{action} 已执行（Mock）")
        return {"draft_id": draft["draft_id"], "status": updated["status"],
                "submitted": True, "action": action, "data_status": "MOCK",
                "updated_at": updated["submitted_at"]}

    async def eam_create(self, args: Dict, actor: Actor) -> Dict:
        workorder_id = args["workorder_id"]
        approval_id = args.get("approval_id") or ""
        if not approval_id:
            pending = [a for a in self.store.mysql.list_approvals(workorder_id)
                       if a.get("status") == "PENDING"]
            if not pending:
                raise NotFound("不存在待审批的派工单")
            approval_id = pending[-1]["approval_id"]
        result = self.dispatch.approve_and_dispatch(
            workorder_id, approval_id, actor, args.get("technician_id", ""),
            args.get("comment", ""))
        return {"workorder_id": workorder_id,
                "eam_workorder_no": result["eam"]["eam_workorder_no"],
                "status": result["workorder"]["status"],
                "assigned_technician_id": result["dispatch"]["assigned_technician_id"],
                "approval_id": approval_id, "data_status": "MOCK"}

    async def eam_update_status(self, args: Dict, actor: Actor) -> Dict:
        workorder_id = args["workorder_id"]
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        result = self.dispatch.client.sync_status(
            args["eam_workorder_no"], args["status"], workorder_id)
        self.wo.update_payload(workorder_id, {
            "eam_sync": {"status": args["status"], "synced_at": now_iso(),
                         "eam_workorder_no": args["eam_workorder_no"]}},
            actor, "eam_status_sync", f"EAM 状态同步为 {args['status']}")
        return {"workorder_id": workorder_id,
                "eam_workorder_no": args["eam_workorder_no"],
                "synced": result.get("synced", False), "status": args["status"],
                "data_status": "MOCK"}

    async def knowledge_publish(self, args: Dict, actor: Actor) -> Dict:
        if self.knowledge is None:
            raise WoError("知识流水线未装配", code="INTERNAL_ERROR")
        result = self.knowledge.ingest(args["workorder_id"], actor,
                                       args.get("commit_sha", ""))
        return {"workorder_id": args["workorder_id"],
                "status": result.get("status"),
                "version": result.get("version"),
                "case_id": (result.get("case") or {}).get("case_id"),
                "regression": result.get("regression")}
