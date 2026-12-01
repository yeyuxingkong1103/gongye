# -*- coding: utf-8 -*-
"""03-4 ERP/EAM MOCK 适配器（进阶多 Agent 用）。

所有结果带 ``data_status: MOCK``；真实接入时替换 BASE_URL 与环境变量即可。
"""
from __future__ import annotations

from typing import Dict, List

from ..common.utils import now_iso


class ERPMock:
    """03-4 ERP/EAM MOCK 适配器（进阶多 Agent 用）；集中维护该职责的数据与行为。"""
    backend = "MOCK"

    STOCK = {
        "SP-INV-IGBT-03": {"name": "IGBT 模块（主起升变频器）", "qty": 0, "warehouse": "中心库",
                           "transfer_eta_h": 48, "alt_warehouse": "华东备件库"},
        "YE3-132M-4": {"name": "三相异步电机 7.5kW", "qty": 1, "warehouse": "二车间备件柜",
                       "transfer_eta_h": 2, "alt_warehouse": ""},
    }

    def query_stock(self, part_no: str) -> Dict:
        item = self.STOCK.get(part_no)
        if not item:
            return {"part_no": part_no, "data_status": "MOCK", "source": "ERP-MOCK",
                    "stock_status": "PENDING_CHECK", "quantity_available": 0,
                    "message": "ERP 未返回该备件，需人工核对编码"}
        status = "IN_STOCK" if item["qty"] > 0 else "OUT_OF_STOCK"
        return {"part_no": part_no, "name": item["name"], "data_status": "MOCK",
                "source": "ERP-MOCK", "stock_status": status,
                "quantity_available": item["qty"], "warehouse": item["warehouse"],
                "transfer_eta_h": item["transfer_eta_h"],
                "alt_warehouse": item["alt_warehouse"], "checked_at": now_iso()}

    def transfer_plan(self, part_no: str) -> Dict:
        stock = self.query_stock(part_no)
        if stock.get("stock_status") == "IN_STOCK":
            return {"part_no": part_no, "action": "直接领用", "eta_h": 0,
                    "data_status": "MOCK"}
        return {"part_no": part_no, "action": "跨库调拨" if stock.get("alt_warehouse") else "紧急采购",
                "eta_h": stock.get("transfer_eta_h", 48), "from": stock.get("alt_warehouse"),
                "data_status": "MOCK", "source": "ERP-MOCK"}


class EAMMock:
    """03-4 ERP/EAM MOCK 适配器（进阶多 Agent 用）；集中维护该职责的数据与行为。"""
    backend = "MOCK"
    TECHNICIANS = [
        {"id": "T-001", "name": "张工（示例）", "skills": ["高压电工证", "变频器", "IGBT"],
         "available": True, "shift": "白班"},
        {"id": "T-002", "name": "李工（示例）", "skills": ["低压电工证", "电机"], "available": True,
         "shift": "白班"},
    ]

    def match_technician(self, skill_required: str, high_risk: bool) -> Dict:
        need_hv = high_risk or "高压" in skill_required
        matched = [t for t in self.TECHNICIANS
                   if (not need_hv or "高压电工证" in t["skills"]) and t["available"]]
        return {"data_status": "MOCK", "source": "EAM-MOCK",
                "required_skill": skill_required, "need_high_voltage": need_hv,
                "matched": matched[:2], "matched_count": len(matched),
                "status": "MATCHED" if matched else "NO_QUALIFIED_TECHNICIAN"}

    def create_workorder(self, diagnosis: Dict, high_risk: bool, approved: bool) -> Dict:
        fc = diagnosis.get("fault_classification", {})
        blocked = high_risk and not approved
        return {"data_status": "MOCK", "source": "EAM-MOCK",
                "workorder_id": f"WO-MOCK-{fc.get('fault_code') or 'GEN'}-001",
                "device_id": fc.get("device_id"), "fault_code": fc.get("fault_code"),
                "status": "PENDING_SUPERVISOR_APPROVAL" if blocked else "CREATED_MOCK",
                "dispatch_allowed": not blocked,
                "blocked_reason": "高风险作业未获主管审批，不得派工" if blocked else "",
                "created_at": now_iso()}
