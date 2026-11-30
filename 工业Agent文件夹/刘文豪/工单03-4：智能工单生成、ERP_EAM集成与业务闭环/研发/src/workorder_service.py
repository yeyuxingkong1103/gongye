"""工单7（03-4）—— 智能工单生成、ERP 备件联动、EAM 派工与状态流转编排。

承接 03-3 诊断六要素 JSON → 生成标准工单 → 并发 ERP 校验备件（缺件预警+
调拨草稿；ERP 未知阻断派工）→ 生成派工推荐 → 主管审批后派工 → 状态留痕。
分层存储：MySQL 主数据 / Redis 状态缓存 / MongoDB 全文与日志。工单号幂等。
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from farmind.models import DiagnosisResult, WorkOrder, WorkOrderStatus   # noqa: E402
from farmind.storage import CacheStore, DocumentStore, RelationalStore    # noqa: E402
from erp_tool import ERPClient, ERPResult                                # noqa: E402
from eam_tool import EAMTool                                            # noqa: E402


class WorkOrderService:
    """工单闭环服务。"""

    def __init__(self, erp: Optional[ERPClient] = None, eam: Optional[EAMTool] = None) -> None:
        self.erp = erp or ERPClient()
        self.eam = eam or EAMTool()
        self.mysql = RelationalStore("workorders", pk="workorder_id")  # 主数据
        self.mongo = DocumentStore("workorders")                       # 全文/日志
        self.cache = CacheStore()                                      # 状态缓存
        self._orders: Dict[str, WorkOrder] = {}

    @staticmethod
    def make_workorder_id(diagnosis: DiagnosisResult, idempotency_key: Optional[str] = None) -> str:
        """生成工单号；给定幂等键时稳定生成（重试不重复建单）。"""
        if idempotency_key:
            return "WO-" + hashlib.md5(idempotency_key.encode("utf-8")).hexdigest()[:10].upper()
        return f"WO-{time.strftime('%Y%m%d')}-{int(time.time() * 1000) % 100000:05d}"

    def build(self, diagnosis: DiagnosisResult, site_id: str,
              idempotency_key: Optional[str] = None) -> WorkOrder:
        """诊断六要素 → 标准工单（字段映射与校验）。"""
        fault = diagnosis.fault_classification
        est = diagnosis.estimated_hours_and_level
        return WorkOrder(
            workorder_id=self.make_workorder_id(diagnosis, idempotency_key),
            device_id=fault.get("device_id", ""), site_id=site_id,
            fault_type=fault.get("fault_type", ""), fault_code=fault.get("fault_code", ""),
            status=WorkOrderStatus.PENDING_CREATE.value,
            confidence_score=diagnosis.confidence_score,
            evidence_sources=diagnosis.evidence_sources,
            repair_steps_with_safety=diagnosis.repair_steps_with_safety,
            required_spares=[dict(s) for s in diagnosis.required_spares],
            estimated_hours=est.get("estimated_hours", 0.0),
            urgency_level=est.get("urgency_level", "P2"),
            assignee_skill_required=est.get("assignee_skill_required", ""),
        )

    async def process(self, diagnosis: DiagnosisResult, site_id: str = "East_China",
                      idempotency_key: Optional[str] = None, approved: bool = False,
                      operator: str = "系统") -> dict:
        """执行工单闭环主流程。"""
        wo = self.build(diagnosis, site_id, idempotency_key)
        status = self.cache.get(f"wo:{wo.workorder_id}")
        if status is not None and wo.workorder_id in self._orders:
            return {"idempotent": True, "workorder": self._orders[wo.workorder_id].to_dict()}

        # 1) 并发 ERP 校验备件
        part_nos = [s["part_no"] for s in wo.required_spares]
        erp_results = await self.erp.query_many(part_nos, site_id) if part_nos else []
        unknown = any(r.stock_data_status == "UNKNOWN" for r in erp_results)
        for spare, r in zip(wo.required_spares, erp_results):
            if r.stock_data_status == "UNKNOWN":
                spare["stock_status"] = "UNKNOWN"
            elif r.is_shortage:
                spare["stock_status"] = "SHORTAGE"
            else:
                spare["stock_status"] = "INSTOCK"
                spare["bin_location"] = r.bin_location
        drafts = ERPClient.transfer_draft(erp_results)

        # 2) 建单 + 派工推荐（未审批不写派工；ERP 未知阻断自动派工）
        blocked = unknown
        dispatch = self.eam.create_and_dispatch(wo, approved=approved and not blocked, operator=operator)
        self._orders[wo.workorder_id] = wo

        # 3) 分层存储 + 状态缓存
        self.mysql.upsert(wo.to_dict())
        self.mongo.insert({"workorder_id": wo.workorder_id, "workorder": wo.to_dict(),
                           "erp_results": [r.to_dict() for r in erp_results],
                           "transfer_drafts": drafts})
        self.mongo.ensure_index("workorder_id")
        self.cache.set(f"wo:{wo.workorder_id}", wo.status, ttl=3600)
        self._flush()

        return {
            "idempotent": False, "workorder": wo.to_dict(), "erp_results": [r.to_dict() for r in erp_results],
            "transfer_drafts": drafts, "dispatch": dispatch,
            "shortage_alert": any(r.is_shortage for r in erp_results),
            "dispatch_blocked": blocked,
        }

    def approve(self, workorder_id: str, operator: str = "维修主管") -> dict:
        """主管审批：通过后才真正派工（写操作需人工确认）。"""
        wo = self._orders.get(workorder_id)
        if not wo:
            return {"error": "工单不存在"}
        if wo.status != WorkOrderStatus.PENDING_APPROVAL.value:
            return {"error": f"状态 {wo.status} 不可审批"}
        # 缺件/未知时仍可派工但需标记（此处保持演示简单：允许审批）
        result = self.eam.create_and_dispatch(wo, approved=True, operator=operator)
        self.mysql.upsert(wo.to_dict())
        self.cache.set(f"wo:{wo.workorder_id}", wo.status, ttl=3600)
        self._flush()
        return {"approved": True, **result}

    def transition(self, workorder_id: str, to_status: str, operator: str = "系统") -> dict:
        """显式状态流转（带合法性校验）。"""
        wo = self._orders.get(workorder_id)
        if not wo:
            return {"error": "工单不存在"}
        ok = self.eam.transition(wo, to_status, operator)
        if ok:
            self.mysql.upsert(wo.to_dict())
            self.cache.set(f"wo:{wo.workorder_id}", wo.status, ttl=3600)
            self._flush()
        return {"ok": ok, "status": wo.status, "valid_next": self._valid_next(wo.status)}

    @staticmethod
    def _valid_next(status: str) -> List[str]:
        from eam_tool import VALID_TRANSITIONS
        return VALID_TRANSITIONS.get(status, [])

    def get(self, workorder_id: str) -> Optional[dict]:
        row = self.mysql.get(workorder_id)
        return row

    def _flush(self) -> None:
        self.mysql.flush()
        self.mongo.flush()
