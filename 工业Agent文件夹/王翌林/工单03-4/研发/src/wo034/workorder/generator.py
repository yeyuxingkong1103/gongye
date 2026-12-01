# -*- coding: utf-8 -*-
"""智能工单生成：诊断 JSON -> 标准工单，含必填校验、脏数据拦截与幂等建单。"""
from __future__ import annotations

import copy
from typing import Dict, List, Optional

from ..common.config import CONFIG, site_code, site_name
from ..common.errors import NotFound, StateTransitionError, WorkOrderBlocked
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso, stable_hash, today_compact
from .constants import STATUS_CREATED, STATUS_PENDING_APPROVAL
from .mapper import DiagnosisMapper
from .schema import WorkOrderSchema

# 安全前置动作关键词：首个维修步骤必须命中其一
SAFETY_KEYWORDS = ("LOTO", "停电", "断电", "隔离", "验电", "挂牌", "切断")
MODIFIABLE_FIELDS = ("required_spares", "estimated_hours_and_level",
                     "repair_steps_with_safety", "confidence_score", "evidence_sources")


class WorkOrderGenerator:
    """工单生成器：校验 -> 映射 -> 编号 -> 幂等落库 -> 留痕。"""

    def __init__(self, store: LayeredStore, events: EventBus,
                 rbac: Optional[RBAC] = None, schema: Optional[WorkOrderSchema] = None) -> None:
        self.store = store
        self.events = events
        self.rbac = rbac or RBAC()
        self.schema = schema or WorkOrderSchema()

    # ---------------- 校验 ----------------
    def guard(self, mapped: Dict) -> List[str]:
        """返回拦截原因列表；空列表代表可建单。"""
        reasons = list(self.schema.missing_elements(mapped))
        evidence = mapped.get("evidence_sources") or []
        if not evidence:
            reasons.append("证据缺失：evidence_sources 为空")
        elif any(not str(item.get("source", "")).strip() for item in evidence):
            reasons.append("证据缺失：存在无 source 的证据条目")
        steps = mapped.get("repair_steps_with_safety") or []
        if not steps:
            reasons.append("安全校验失败：缺少维修步骤")
        else:
            first = steps[0]
            if not first.get("is_safety_warning"):
                reasons.append("安全校验失败：首步未标记为安全警告步骤")
            if not any(k in str(first.get("action", "")) for k in SAFETY_KEYWORDS):
                reasons.append("安全校验失败：首步缺少停电/LOTO/验电等前置隔离动作")
        for step in steps:
            if len(str(step.get("action", "")).strip()) < 4:
                reasons.append(f"脏数据：步骤 {step.get('step_order')} 动作描述过短")
        for spare in mapped.get("required_spares") or []:
            if not str(spare.get("part_no", "")).startswith("SP-"):
                reasons.append(f"脏数据：备件编码非法 {spare.get('part_no')}")
            if int(spare.get("quantity", 0) or 0) <= 0:
                reasons.append(f"脏数据：备件 {spare.get('part_no')} 数量必须 > 0")
        fc = mapped.get("fault_classification") or {}
        if not str(fc.get("device_id", "")).strip():
            reasons.append("必填缺失：device_id")
        if not str(fc.get("fault_code", "")).strip():
            reasons.append("必填缺失：fault_code")
        return reasons

    # ---------------- 生成 ----------------
    def preview(self, diagnosis: Dict, site_id: str = "") -> Dict:
        mapped = DiagnosisMapper.map(diagnosis, site_id)
        reasons = self.guard(mapped)
        return {"blocked": bool(reasons), "reasons": reasons, "mapped": mapped,
                "requires_senior_review": mapped["confidence_score"] < CONFIG.CONFIDENCE_THRESHOLD}

    def create(self, diagnosis: Dict, actor: Actor, site_id: str = "",
               request_id: str = "") -> Dict:
        mapped = DiagnosisMapper.map(diagnosis, site_id)
        target_site = mapped["site_id"] or site_name(site_id)
        self.rbac.check(actor, "workorder.create", site=target_site)
        reasons = self.guard(mapped)
        if reasons:
            draft = {"device_id": mapped["fault_classification"].get("device_id"),
                     "fault_code": mapped["fault_classification"].get("fault_code"),
                     "reasons": reasons, "operator": actor.user_id, "created_at": now_iso()}
            self.store.mongo.insert("workorder_blocked", draft)
            self.events.emit("workorder.blocked", "", draft, actor=actor.user_id)
            raise WorkOrderBlocked("诊断结果不完整/证据缺失/安全校验失败，已拦截建单",
                                   details={"reasons": reasons, "draft": draft})

        idem_key = stable_hash({"site": target_site, "date": today_compact(),
                                "diagnosis": mapped, "request_id": request_id or "default"})
        existing = self.store.mysql.get_by_idempotency(idem_key)
        if existing:
            return {"workorder": existing, "idempotent_replay": True,
                    "idempotency_key": idem_key}

        created_at = now_iso()
        doc = self._assemble(mapped, idem_key, actor, created_at)
        for attempt in range(6):
            workorder_no = self._allocate_no(target_site, attempt)
            doc["workorder_id"] = workorder_no
            doc["workorder_no"] = workorder_no
            doc["audit"]["idempotency_key"] = idem_key
            self.schema.assert_valid(doc)
            result = self.store.mysql.create_workorder({
                "workorder_id": workorder_no, "workorder_no": workorder_no,
                "idempotency_key": idem_key, "source": doc["source"],
                "site_id": doc["site_id"], "device_id": doc["fault_classification"]["device_id"],
                "fault_type": doc["fault_classification"]["fault_type"],
                "fault_code": doc["fault_classification"]["fault_code"],
                "status": STATUS_CREATED, "assigned_technician_id": "",
                "assigned_technician_name": "", "estimated_hours":
                doc["estimated_hours_and_level"]["estimated_hours"], "actual_hours": None,
                "urgency_level": doc["estimated_hours_and_level"]["urgency_level"],
                "confidence_score": doc["confidence_score"], "payload_json": doc,
                "revision": 1, "created_at": created_at, "updated_at": created_at,
            })
            if result.get("inserted"):
                break
            existing = result.get("workorder")
            if existing:
                return {"workorder": existing, "idempotent_replay": True,
                        "idempotency_key": idem_key}
        else:
            raise StateTransitionError("工单号分配冲突，建单失败")

        self.store.mysql.append_status_log(
            workorder_no, "", STATUS_CREATED, "create", actor.user_id, actor.role,
            "由 03-3 诊断结果自动生成", {"idempotency_key": idem_key})
        self.store.mongo.insert("workorder_docs", {
            "workorder_id": workorder_no, "workorder_no": workorder_no, "revision": 1,
            "status": STATUS_CREATED, "document": doc, "created_at": created_at})
        self.events.emit("workorder.created", workorder_no, {
            "device_id": doc["fault_classification"]["device_id"],
            "fault_code": doc["fault_classification"]["fault_code"],
            "confidence": doc["confidence_score"], "site_id": doc["site_id"]},
            actor=actor.user_id)
        return {"workorder": self.store.mysql.get(workorder_no),
                "idempotent_replay": False, "idempotency_key": idem_key,
                "requires_senior_review": doc["audit"]["requires_senior_review"]}

    def _assemble(self, mapped: Dict, idem_key: str, actor: Actor, created_at: str) -> Dict:
        doc = copy.deepcopy(mapped)
        doc.update({
            "workorder_id": "", "workorder_no": "", "status": STATUS_CREATED,
            "created_at": created_at, "updated_at": created_at,
            "dispatch": {"strategy": "manual_confirm", "status": "NONE"},
            "approvals": [], "feedback": {},
            "knowledge": {"status": "NOT_INGESTED", "version": None},
            "audit": {
                "idempotency_key": idem_key,
                "created_by": actor.to_dict(),
                "schema_version": "workorder-schema-1.0.0",
                "requires_senior_review": mapped["confidence_score"] < CONFIG.CONFIDENCE_THRESHOLD,
                "confidence_threshold": CONFIG.CONFIDENCE_THRESHOLD,
            },
        })
        return doc

    def _allocate_no(self, site: str, attempt: int) -> str:
        date = today_compact()
        code = site_code(site)
        pattern = f"WO-{date}-{code}-%"
        seq = self.store.mysql.count_like(pattern) + 1 + attempt
        return f"WO-{date}-{code}-{seq:04d}"

    # ---------------- 修改 ----------------
    def modify(self, workorder_id: str, changes: Dict, actor: Actor,
               comment: str = "") -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        if wo["status"] not in (STATUS_CREATED, STATUS_PENDING_APPROVAL):
            raise StateTransitionError(
                f"状态 {wo['status']} 不允许修改，仅待创建/待审批可改",
                details={"allowed_statuses": [STATUS_CREATED, STATUS_PENDING_APPROVAL]})
        self.rbac.check(actor, "workorder.create", site=wo["site_id"])
        full = copy.deepcopy(wo.get("payload") or {})
        before, applied = {}, {}
        for key in MODIFIABLE_FIELDS:
            if key in changes:
                before[key] = copy.deepcopy(full.get(key))
                full[key] = changes[key]
                applied[key] = changes[key]
        if not applied:
            return {"workorder": wo, "modified": []}
        full["updated_at"] = now_iso()
        self.schema.assert_valid(full)
        updated = self.store.mysql.update(workorder_id, {
            "payload_json": full, "updated_at": full["updated_at"],
            "estimated_hours": full["estimated_hours_and_level"]["estimated_hours"],
            "urgency_level": full["estimated_hours_and_level"]["urgency_level"]})
        self.store.mysql.append_status_log(
            workorder_id, wo["status"], wo["status"], "modify", actor.user_id, actor.role,
            comment or "工单修改", {"before": before, "after": applied})
        self.store.mongo.insert("state_logs", {
            "workorder_id": workorder_id, "from_status": wo["status"],
            "to_status": wo["status"], "action": "modify", "operator": actor.user_id,
            "role": actor.role, "comment": comment, "created_at": now_iso(),
            "payload": {"before": before, "after": applied}})
        return {"workorder": updated, "modified": sorted(applied.keys()),
                "before": before}
