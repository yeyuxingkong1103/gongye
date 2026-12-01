"""
工单03-4 标准工单生成与状态流转服务。

核心保障：
- 诊断结果不完整 / 证据缺失 / 安全校验失败 → 拦截建单；
- 幂等：以工单号为唯一键，同一诊断重复提交不重复建单；
- 状态机：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭；
- 每次状态变更写 MySQL（SQLite）与 MongoDB 文档，并触发事件供 04/05 消费。
"""
import hashlib
from datetime import datetime
from typing import Dict, List, Optional

from app import config
from app.models import SafetyInfo, TRANSITIONS, WorkOrder, WorkOrderStatus
from app.services.dispatch import get_dispatch
from app.services.eam import EAMError, get_eam
from app.services.erp import get_erp
from app.services.permission import get_permission
from app.storage import get_stores


class WorkOrderIntercepted(Exception):
    """诊断结果不满足建单条件。"""


class WorkOrderService:
    def __init__(self):
        self.stores = get_stores()

    # ---------- 建单 ----------
    @staticmethod
    def validate_diagnosis(diagnosis: Dict) -> List[str]:
        """建单前拦截校验，返回问题列表。"""
        problems = []
        if not diagnosis.get("fault_classification", {}).get("device_id"):
            problems.append("缺少设备编号")
        if not diagnosis.get("fault_classification", {}).get("fault_code"):
            problems.append("缺少故障码")
        if not diagnosis.get("evidence_sources"):
            problems.append("证据链为空，禁止生成工单")
        if not diagnosis.get("safety_check", {}).get("passed"):
            problems.append("安全校验未通过，禁止生成工单")
        review = diagnosis.get("review", {})
        if diagnosis.get("confidence_score", 0) < 0.75 and review.get("status") not in ("APPROVED", "AUTO_PASSED"):
            problems.append("低置信度诊断未经专家审核，禁止生成工单")
        if not diagnosis.get("repair_steps_with_safety"):
            problems.append("维修步骤为空，禁止生成工单")
        return problems

    async def create_from_diagnosis(self, diagnosis: Dict, operator: str = "03-3 诊断Agent",
                                    scenario: str = "normal") -> Dict:
        problems = self.validate_diagnosis(diagnosis)
        if problems:
            self.stores.events.publish("workorder.intercepted", diagnosis.get("diagnosis_id", ""),
                                       {"reasons": problems})
            raise WorkOrderIntercepted("；".join(problems))

        diagnosis_id = diagnosis.get("diagnosis_id") or "DIA-" + hashlib.md5(
            str(diagnosis).encode()).hexdigest()[:10]
        lock_key = f"idem:{diagnosis_id}"
        if not self.stores.cache.acquire(lock_key):
            raise WorkOrderIntercepted("同一诊断正在建单，请勿重复提交")
        try:
            # 幂等：同一诊断已建单则直接返回
            for existing in self.stores.db.list():
                if existing.get("source_diagnosis_id") == diagnosis_id:
                    return {**existing, "idempotent": True}

            fc = diagnosis["fault_classification"]
            order = WorkOrder(
                workorder_id="WO-" + datetime.now().strftime("%Y%m%d%H%M%S%f")[:18],
                workorder_no=self.stores.db.next_no("WO"),
                source_diagnosis_id=diagnosis_id, trace_id=diagnosis.get("trace_id", ""),
                device_id=fc["device_id"], device_name=fc.get("device_name", ""),
                site="East_China" if "East" in fc.get("site", "East_China") else fc.get("site", "East_China"),
                site_name=fc.get("site", ""),
                fault_code=fc["fault_code"], fault_type=fc["fault_type"],
                severity=diagnosis.get("estimated_hours_and_level", {}).get("urgency_level", "P2"),
                confidence=diagnosis.get("confidence_score", 0),
                diagnosis_summary=diagnosis.get("diagnosis_summary", ""),
                root_causes=fc.get("root_cause", []),
                evidence_count=len(diagnosis.get("evidence_sources", [])),
                evidence_digest=[e.get("evidence_id", "") + ":" + e.get("source", "")
                                 for e in diagnosis.get("evidence_sources", [])[:5]],
                estimated_hours=diagnosis.get("estimated_hours_and_level", {}).get("estimated_hours", 2.0),
                urgency_level=diagnosis.get("estimated_hours_and_level", {}).get("urgency_level", "P2"),
                safety=SafetyInfo(
                    passed=True, violations=[], requires_approval=True,
                    loto_steps=[s["action"] for s in diagnosis.get("repair_steps_with_safety", []) if s.get("is_safety_warning")],
                ),
                repair_steps=diagnosis.get("repair_steps_with_safety", []),
                created_by=operator,
            )
            order.spares = self._base_spares(diagnosis)
            order.dispatch.required_skill = diagnosis.get("estimated_hours_and_level", {}).get(
                "assignee_skill_required", "电气维修")
            order.dispatch.required_certifications = get_dispatch().required_certifications(
                order.fault_type, order.safety.requires_approval)
            order.dispatch.recommended = get_dispatch().recommend(
                order.site, order.fault_type, order.dispatch.required_certifications)["candidates"]

            # ERP 并发核验备件：异常则阻断派工，缺件生成调拨草稿
            erp_results = await get_erp().query_many(
                [{"part_no": s.part_no} for s in order.spares], order.site,
                scenario=scenario) if order.spares else []
            erp = get_erp()
            block_dispatch = False
            for spare, result in zip(order.spares, erp_results):
                spare.local_stock = result.get("local_stock")
                spare.safety_stock = result.get("safety_stock")
                spare.is_shortage = result.get("is_shortage")
                spare.bin_location = result.get("bin_location")
                spare.cross_warehouse = result.get("cross_warehouse", [])
                spare.stock_status = result.get("stock_status", "UNKNOWN")
                spare.stock_data_status = result.get("stock_data_status", "MOCK")
                spare.source = result.get("source", "")
                spare.checked_at = result.get("checked_at")
                if result.get("block_dispatch"):
                    block_dispatch = True
                if spare.is_shortage:
                    order.transfer_drafts.append(erp.build_transfer_draft(result, order.site, spare.quantity))
            if block_dispatch:
                order.dispatch.recommended = []
                order.status = WorkOrderStatus.PENDING_CREATE
            else:
                order.status = WorkOrderStatus.PENDING_APPROVAL

            payload = order.model_dump()
            payload["status"] = order.status.value
            self.stores.db.save(payload)
            self.stores.docs.save(payload)
            self._log_transition(order.workorder_id, "", order.status.value, operator, "诊断结果生成工单")
            self.stores.cache.set(f"workorder:{order.workorder_id}", payload, ttl=600)
            self.stores.cache.push("dispatch:queue", {"workorder_id": order.workorder_id,
                                                      "status": order.status.value,
                                                      "site": order.site})
            self.stores.events.publish("workorder.created", order.workorder_id,
                                       {"status": order.status.value, "block_dispatch": block_dispatch,
                                        "spares": [s.stock_status for s in order.spares]})
            return payload
        finally:
            self.stores.cache.release(lock_key)

    @staticmethod
    def _base_spares(diagnosis: Dict) -> list:
        from app.models import SpareItem
        return [SpareItem(part_no=s["part_no"], name=s.get("name", ""), quantity=s.get("quantity", 1))
                for s in diagnosis.get("required_spares", [])]

    # ---------- 状态流转 ----------
    def _log_transition(self, workorder_id: str, from_status: str, to_status: str,
                        operator: str, reason: str) -> None:
        self.stores.db.log_transition(workorder_id, from_status, to_status, operator, reason)
        self.stores.docs.append_event(workorder_id, {
            "type": "STATUS_CHANGED", "from": from_status, "to": to_status,
            "operator": operator, "reason": reason})

    def transition(self, workorder_id: str, to_status: str, operator: str, reason: str = "") -> Dict:
        """显式状态机流转；非法流转直接拒绝。"""
        order = self.stores.db.get(workorder_id)
        if not order:
            raise ValueError("工单不存在")
        current = WorkOrderStatus(order["status"])
        target = WorkOrderStatus(to_status)
        if target not in TRANSITIONS[current]:
            raise ValueError(f"非法状态流转：{current.value} → {target.value}")
        order["status"] = target.value
        order["updated_at"] = datetime.now().isoformat()
        self.stores.db.save(order)
        self.stores.docs.save(order)
        self._log_transition(workorder_id, current.value, target.value, operator, reason)
        self.stores.cache.set(f"workorder:{workorder_id}", order, ttl=600)
        self.stores.events.publish("workorder.status_changed", workorder_id,
                                   {"from": current.value, "to": target.value, "operator": operator})
        return order

    def approve_dispatch(self, workorder_id: str, technician_id: str, reviewer: str, role: str = "supervisor") -> Dict:
        """维修主管审批派工：先校验权限、资质，再创建 EAM 工单。"""
        order = self.stores.db.get(workorder_id)
        if not order:
            raise ValueError("工单不存在")
        get_permission().check(role, "dispatch:approve", site=order["site"], target_site=order["site"])
        if order["status"] != WorkOrderStatus.PENDING_APPROVAL.value:
            raise ValueError(f"当前状态 {order['status']} 不允许派工审批")
        if any(spare.get("stock_status") == "UNKNOWN" for spare in order.get("spares", [])):
            raise ValueError("备件库存状态未知（ERP 异常），禁止自动派工")
        candidate = next((c for c in order.get("dispatch", {}).get("recommended", [])
                          if c["technician_id"] == technician_id), None)
        if not candidate:
            raise ValueError("该人员不在推荐名单中，可能不满足资质或已跨基地，禁止派工")
        # 先写入审批与人员信息，再用同一份数据调用 EAM（EAM 会再次校验审批、安全、人员）
        order["dispatch"].update({"approved_by": reviewer, "approved_at": datetime.now().isoformat(),
                                  "assignee": candidate["name"], "assignee_id": technician_id})
        eam = get_eam().create_and_dispatch(order)
        order["eam_workorder_no"] = eam["eam_workorder_no"]
        order["status"] = WorkOrderStatus.DISPATCHED.value
        order["updated_at"] = datetime.now().isoformat()
        self.stores.db.save(order)
        self.stores.docs.save(order)
        self._log_transition(workorder_id, WorkOrderStatus.PENDING_APPROVAL.value,
                             WorkOrderStatus.DISPATCHED.value, reviewer, "主管审批派工并同步 EAM")
        self.stores.events.publish("workorder.dispatched", workorder_id,
                                   {"assignee": candidate["name"], "eam": eam["eam_workorder_no"]})
        return order

    def cancel(self, workorder_id: str, operator: str = "王主管") -> Dict:
        return self.transition(workorder_id, WorkOrderStatus.CANCELLED.value, operator, "人工取消")

    def get(self, workorder_id: str) -> Optional[Dict]:
        return self.stores.db.get(workorder_id)

    def list(self, status: str = None, site: str = None) -> List[Dict]:
        return self.stores.db.list(status, site)

    def transitions(self, workorder_id: str) -> List[Dict]:
        return self.stores.db.transitions(workorder_id)


_service = None


def get_workorder_service() -> WorkOrderService:
    global _service
    if _service is None:
        _service = WorkOrderService()
    return _service
