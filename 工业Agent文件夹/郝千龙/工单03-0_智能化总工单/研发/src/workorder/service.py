# -*- coding: utf-8 -*-
"""工单生成、审批、状态机与外部系统编排（工单 03-4）。

状态机：
    待人工确认 → 待审批 → 已派工 → 维修中 → 待验收 → 已闭环
                    ↘ 已驳回（主管驳回）
任何跨状态跳转都会被 ``transition`` 拒绝并记录审计日志。

幂等：workorder_id = WO-{日期}-{device+fault+trace 哈希前 6 位}，
重复提交返回同一张工单（EAM 侧同样按唯一键去重）。
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Dict, List

from src.core.config import get_settings
from src.core.storage import JSONDocStore, SQLiteStore
from src.tools.eam import EamClient
from src.tools.erp import ErpClient
from src.workorder.dispatcher import DispatchEngine

STATUS_FLOW = {
    "待人工确认": ["待审批", "已驳回"],
    "待审批": ["已派工", "已驳回"],
    "已派工": ["维修中"],
    "维修中": ["待验收"],
    "待验收": ["已闭环", "维修中"],
    "已闭环": [],
    "已驳回": ["待审批"],
}
REQUIRED_FIELDS = ["device_id", "fault_type", "fault_code", "site_id",
                   "repair_steps", "required_spares", "confidence_score"]


class WorkOrderService:
    """工单领域服务。"""

    def __init__(self, config_path: str | None = None,
                 eam: EamClient | None = None, erp: ErpClient | None = None) -> None:
        self.settings = get_settings(config_path)
        self.db = SQLiteStore(self.settings.paths["storage_dir"] / "metadata.db")
        self.docs = JSONDocStore(self.settings.paths["storage_dir"] / "mongo")
        self.eam = eam or EamClient(self.settings.section("eam"))
        self.erp = erp or ErpClient(self.settings.section("erp"))
        self.dispatcher = DispatchEngine()
        self.audit: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    @staticmethod
    def _workorder_id(device_id: str, fault_code: str, trace_id: str) -> str:
        digest = hashlib.sha1(f"{device_id}:{fault_code}:{trace_id}".encode()).hexdigest()[:6]
        return f"WO-{time.strftime('%Y%m%d')}-{digest.upper()}"

    def validate(self, payload: Dict[str, Any]) -> List[str]:
        """字段完整性校验，返回缺失字段列表。"""
        missing = [f for f in REQUIRED_FIELDS if payload.get(f) in (None, "", [], {})]
        if payload.get("repair_steps"):
            first = payload["repair_steps"][0]
            if not first.get("is_safety_warning"):
                missing.append("repair_steps[0].is_safety_warning")
        return missing

    # ------------------------------------------------------------------
    async def create(self, diagnosis: Dict[str, Any], device_id: str, site_id: str,
                     operator: str, urgency_level: str | None = None,
                     approved_by: str | None = None) -> Dict[str, Any]:
        """由诊断结果创建工单：校验 → 幂等入库 → 备件核验 → 派工建议。"""
        fault = diagnosis.get("fault_classification", {})
        trace_id = diagnosis.get("trace_id", "")
        workorder_id = self._workorder_id(device_id, fault.get("fault_code", ""), trace_id)
        payload = {
            "workorder_id": workorder_id, "device_id": device_id, "site_id": site_id,
            "fault_type": fault.get("fault_type"), "fault_code": fault.get("fault_code"),
            "root_cause": fault.get("root_cause", []),
            "confidence_score": diagnosis.get("confidence_score"),
            "repair_steps": diagnosis.get("repair_steps_with_safety", []),
            "required_spares": diagnosis.get("required_spares", []),
            "urgency_level": urgency_level or diagnosis.get("estimated_hours_and_level", {}).get("urgency_level", "P2"),
            "estimated_hours": diagnosis.get("estimated_hours_and_level", {}).get("estimated_hours"),
            "required_skill": diagnosis.get("estimated_hours_and_level", {}).get("assignee_skill_required", "低压电工"),
            "trace_id": trace_id, "operator": operator,
            "high_risk": bool(diagnosis.get("safety_check", {}).get("high_risk")),
        }
        missing = self.validate(payload)
        if missing:
            return {"ok": False, "error": "工单字段不完整", "missing": missing,
                    "workorder_id": workorder_id}

        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        inserted = self.db.insert_workorder({
            "workorder_id": workorder_id, "device_id": device_id, "site_id": site_id,
            "fault_type": payload["fault_type"], "fault_code": payload["fault_code"],
            "status": "待审批", "assignee": None,
            "confidence": payload["confidence_score"],
            "estimated_hours": payload["estimated_hours"],
            "urgency_level": payload["urgency_level"], "created_at": now, "updated_at": now,
        })
        if not inserted:
            return {"ok": True, "idempotent": True, "workorder_id": workorder_id,
                    "status": self.db.get_workorder(workorder_id)["status"],
                    "message": "工单已存在，未重复创建"}

        # 备件库存核验（ERP 失败 -> 阻断自动派工）
        inventory = await self._check_spares(payload["required_spares"], site_id)
        if not inventory["allow_auto_dispatch"]:
            payload["inventory_blocked"] = True

        # 技能匹配与派工建议（高风险必须审批）
        techs = await self.eam.query_technicians(site_id, payload["required_skill"])
        dispatch = self.dispatcher.rank(techs, payload)
        assignee = None
        status = "待审批"
        if approved_by and inventory["allow_auto_dispatch"] and dispatch["recommended"]:
            assignee = dispatch["recommended"]["tech_id"]
            status = "已派工"
        self.db.update_workorder_status(workorder_id, status, assignee, operator,
                                        "创建工单", time.strftime("%Y-%m-%dT%H:%M:%S"))

        eam_result = await self.eam.create_and_dispatch(
            {**payload, "assignee": assignee}, approved_by=approved_by if assignee else None)
        record = {
            "ok": True, "idempotent": False, "workorder_id": workorder_id,
            "status": status, "assignee": assignee,
            "dispatch": dispatch, "inventory": inventory,
            "transfer_drafts": self._transfer_drafts(inventory, site_id),
            "eam_response": eam_result, "payload": payload,
        }
        self.docs.insert("workorders", record)
        self._audit(workorder_id, operator, "create", status)
        return record

    # ------------------------------------------------------------------
    async def _check_spares(self, spares: List[Dict[str, Any]], site_id: str) -> Dict[str, Any]:
        parts = [{"part_no": s["part_no"], "quantity": s.get("quantity", 1)} for s in spares]
        if not parts:
            return {"items": [], "shortage_count": 0, "unknown_count": 0,
                    "allow_auto_dispatch": True, "data_status": "NONE"}
        return await self.erp.query_many(parts, site_id)

    @staticmethod
    def _transfer_drafts(inventory: Dict[str, Any], site_id: str) -> List[Dict[str, Any]]:
        """本地缺件时生成跨仓调拨草稿（只生成草稿，不自动扣减库存）。"""
        drafts = []
        for item in inventory.get("items", []):
            if item.get("is_shortage") and item.get("cross_warehouse"):
                best = item["cross_warehouse"][0]
                drafts.append({
                    "type": "TRANSFER_DRAFT", "part_no": item["part_no"],
                    "from_site": best["site"], "to_site": site_id,
                    "quantity": item.get("quantity", 1),
                    "eta_days": best["eta_days"],
                    "status": "待主管审批（不会自动扣减库存）",
                })
        return drafts

    # ------------------------------------------------------------------
    def transition(self, workorder_id: str, target: str, operator: str,
                   role: str = "supervisor", reason: str = "") -> Dict[str, Any]:
        """执行状态流转，非法跳转直接拒绝并记录审计。"""
        order = self.db.get_workorder(workorder_id)
        if not order:
            return {"ok": False, "error": "工单不存在"}
        allowed = STATUS_FLOW.get(order["status"], [])
        if target not in allowed:
            self._audit(workorder_id, operator, f"illegal:{order['status']}->{target}", "REJECTED")
            return {"ok": False, "error": f"非法状态流转 {order['status']} -> {target}",
                    "allowed": allowed}
        if target == "已派工" and role not in ("supervisor", "admin"):
            return {"ok": False, "error": "仅主管/管理员可审批派工"}
        ok = self.db.update_workorder_status(workorder_id, target, None, operator, reason,
                                             time.strftime("%Y-%m-%dT%H:%M:%S"))
        self._audit(workorder_id, operator, f"{order['status']}->{target}", reason)
        return {"ok": ok, "workorder_id": workorder_id, "status": target}

    async def approve_and_dispatch(self, workorder_id: str, approver: str,
                                   role: str = "supervisor") -> Dict[str, Any]:
        """主管审批并派工（高风险工单强制审批）。"""
        order = self.db.get_workorder(workorder_id)
        if not order:
            return {"ok": False, "error": "工单不存在"}
        if role not in ("supervisor", "admin"):
            return {"ok": False, "error": "仅主管/管理员可审批"}
        record = self.docs.find_one("workorders", lambda d: d.get("workorder_id") == workorder_id)
        payload = (record or {}).get("payload", {})
        techs = await self.eam.query_technicians(order["site_id"], payload.get("required_skill", ""))
        ranking = self.dispatcher.rank(techs, payload)
        if not ranking["recommended"]:
            return {"ok": False, "error": "无符合资质且在岗的技师", "ranking": ranking}
        assignee = ranking["recommended"]["tech_id"]
        result = self.transition(workorder_id, "已派工", approver, role, "主管审批通过")
        if result["ok"]:
            await self.eam.create_and_dispatch({**payload, "assignee": assignee}, approved_by=approver)
            self.db.update_workorder_status(workorder_id, "已派工", assignee, approver,
                                            "分配技师", time.strftime("%Y-%m-%dT%H:%M:%S"))
            result.update({"assignee": assignee, "ranking": ranking})
        return result

    # ------------------------------------------------------------------
    def get(self, workorder_id: str) -> Dict[str, Any] | None:
        order = self.db.get_workorder(workorder_id)
        if not order:
            return None
        events = self.docs.find("workorders", lambda d: d.get("workorder_id") == workorder_id)
        return {"workorder": order, "events": events}

    def _audit(self, workorder_id: str, operator: str, action: str, detail: str) -> None:
        self.audit.append({"workorder_id": workorder_id, "operator": operator,
                           "action": action, "detail": detail,
                           "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        self.docs.insert("workorder_audit", self.audit[-1])
