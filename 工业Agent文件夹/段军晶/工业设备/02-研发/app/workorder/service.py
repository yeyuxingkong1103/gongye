# -*- coding: utf-8 -*-
"""
智能工单生成、审批派工与数据飞轮（对应工单 03-4 任务 1/3/4/5）
--------------------------------------------------------------
- 承接诊断 Agent 六要素 JSON，生成标准 EAM 工单（幂等、必填校验、证据/安全拦截）。
- 分层存储：主数据写 SQLite（模拟 MySQL），全文与日志写文档库（模拟 MongoDB），
  派工队列与状态缓存写 Redis/本地 TTL。
- 显式状态机：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭（可退回）。
- 维修反馈 + 专家审核；审核通过才允许沉淀知识，沉淀前建快照，失败可回滚。
- 越权写操作（低权限建单/派工/调拨）一律拒绝并告警留痕。
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.storage import HybridCache, JsonDocumentStore, JsonLite, SnapshotManager, SqliteMainStore
from app.integrations.eam import EamClient
from app.integrations.erp import ErpClient
from app.knowledge.chunker import Chunk
from app.knowledge.knowledge_base import KnowledgeBase

STATUS_FLOW: Dict[str, List[str]] = {
    "待创建": ["待审批"],
    "待审批": ["已派工", "已取消"],
    "已派工": ["维修中", "已取消"],
    "维修中": ["待审核"],
    "待审核": ["已关闭", "已退回"],
    "已退回": ["维修中"],
    "已关闭": [],
    "已取消": [],
}


class PermissionDenied(Exception):
    """越权操作异常。"""


@dataclass
class WorkOrder:
    """标准工单对象（字段对齐 EAM 六要素）。"""

    workorder_id: str
    device_id: str
    site_id: str
    fault_type: str
    fault_code: str
    confidence: float
    status: str = "待创建"
    assignee: Optional[str] = None
    estimated_hours: float = 0.0
    urgency_level: str = "P2"
    required_skill: str = ""
    evidence_sources: List[Dict[str, Any]] = field(default_factory=list)
    repair_steps_with_safety: List[Dict[str, Any]] = field(default_factory=list)
    required_spares: List[Dict[str, Any]] = field(default_factory=list)
    root_cause: List[Dict[str, Any]] = field(default_factory=list)
    trace_id: str = ""
    session_id: str = ""
    created_at: str = ""
    updated_at: str = ""
    approval: Dict[str, Any] = field(default_factory=dict)
    inventory: Dict[str, Any] = field(default_factory=dict)
    dispatch: Dict[str, Any] = field(default_factory=dict)
    feedback: Dict[str, Any] = field(default_factory=dict)
    expert_review: Dict[str, Any] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)
    data_status: str = "MOCK"

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()

    # 兼容字典式访问，便于业务代码以 order["status"] 形式读写
    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        setattr(self, key, value)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class WorkOrderService:
    """工单业务服务：生成、审批、派工、反馈、审核、知识沉淀。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.kb = KnowledgeBase.get()
        self.kb.ensure_ready()
        self.sql = SqliteMainStore()
        self.docs = JsonDocumentStore()
        self.cache = HybridCache("workorder")
        self.erp = ErpClient()
        self.eam = EamClient()
        self.snapshot = SnapshotManager()
        self.failure_queue = self.settings.runtime_dir / "workorders" / "failure_queue.jsonl"

    # ------------------------------------------------------------------
    # 1. 工单生成
    # ------------------------------------------------------------------
    async def generate(self, diagnosis: Dict[str, Any], operator: str = "诊断Agent",
                       role: str = "agent", site_id: Optional[str] = None) -> Dict[str, Any]:
        validation = self._validate_diagnosis(diagnosis)
        if not validation["passed"]:
            self._audit("generate_blocked", {"errors": validation["errors"]}, operator)
            return {"success": False, "stage": "VALIDATION_FAILED",
                    "errors": validation["errors"], "workorder": None}
        fault = diagnosis["fault_classification"]
        site_id = site_id or self.settings.site_default
        wo_id = self._workorder_id(diagnosis)
        existing = self.docs.find("workorders", limit=50, workorder_id=wo_id)
        if existing:
            return {"success": True, "idempotent_replay": True, "workorder": existing[-1],
                    "message": "工单已存在，返回原工单（幂等）"}

        estimate = diagnosis.get("estimated_hours_and_level", {})
        order = WorkOrder(
            workorder_id=wo_id, device_id=fault.get("device_id", ""), site_id=site_id,
            fault_type=fault.get("fault_type", ""), fault_code=fault.get("fault_code", ""),
            confidence=float(diagnosis.get("confidence_score", 0)),
            estimated_hours=float(estimate.get("estimated_hours", 0)),
            urgency_level=estimate.get("urgency_level", "P2"),
            required_skill=estimate.get("assignee_skill_required", ""),
            evidence_sources=diagnosis.get("evidence_sources", []),
            repair_steps_with_safety=diagnosis.get("repair_steps_with_safety", []),
            required_spares=diagnosis.get("required_spares", []),
            root_cause=fault.get("root_cause", []),
            trace_id=diagnosis.get("trace_id", ""), session_id=diagnosis.get("session_id", ""),
            created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            updated_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            history=[], data_status=diagnosis.get("data_status", "MOCK"),
        )
        self._transition(order, "待审批", operator, role, "诊断结果生成，等待主管审批")

        # 并发查询备件库存；缺件预警 + 调拨草稿；未知库存阻断派工
        requirements = [{"part_no": s["part_no"], "quantity": s.get("quantity", 1)}
                        for s in order.required_spares if s.get("part_no")]
        order.inventory = await self.erp.query_many(requirements, site_id)
        for spare in order.required_spares:
            matched = next((i for i in order.inventory.get("items", [])
                            if i.get("part_no") == spare.get("part_no")), None)
            if matched:
                spare["bin_location"] = matched.get("bin_location")
                spare["stock_status"] = "SHORTAGE" if matched.get("is_shortage") else "INSTOCK"
                spare["local_stock"] = matched.get("local_stock")
                spare["stock_data_status"] = matched.get("stock_data_status")
        # 派工推荐（仅推荐，未审批不下发）
        order.dispatch = self.eam.match_technicians(
            site_id, order.required_skill,
            "变频器" if "变频" in order.fault_type else "电机", order.urgency_level)
        if order.dispatch.get("recommendations"):
            order.assignee = order.dispatch["recommendations"][0]["name"]

        self._persist(order)
        self._audit("generate", {"workorder_id": wo_id, "site": site_id}, operator)
        return {"success": True, "idempotent_replay": False, "workorder": self._enrich(order),
                "validation": validation}

    def _validate_diagnosis(self, diagnosis: Dict[str, Any]) -> Dict[str, Any]:
        errors: List[str] = []
        required = ("fault_classification", "confidence_score", "evidence_sources",
                    "repair_steps_with_safety", "required_spares", "estimated_hours_and_level")
        for key in required:
            # required_spares 允许为空列表（部分故障无需换件），但字段必须存在
            if key not in diagnosis:
                errors.append(f"缺少六要素字段：{key}")
        if not diagnosis.get("evidence_sources"):
            errors.append("诊断缺少可溯源证据，禁止生成工单")
        steps = diagnosis.get("repair_steps_with_safety") or []
        if not steps or not steps[0].get("is_safety_warning"):
            errors.append("维修步骤未置顶 LOTO 安全警告，禁止生成工单")
        elif not all(k in str(steps[0].get("action", "")) for k in ("停电", "验电", "接地", "挂牌")):
            errors.append("LOTO 关键步骤缺失，禁止生成工单")
        if diagnosis.get("review_status") == "PENDING_REVIEW":
            errors.append("低置信度诊断未完成人工审核，禁止生成工单")
        return {"passed": not errors, "errors": errors}

    def _workorder_id(self, diagnosis: Dict[str, Any]) -> str:
        seed = f"{diagnosis.get('session_id')}|{diagnosis.get('trace_id')}|{diagnosis.get('fault_classification', {}).get('fault_code')}"
        return f"WO-{datetime.now().strftime('%Y%m%d')}-{hashlib.md5(seed.encode()).hexdigest()[:6].upper()}"

    # ------------------------------------------------------------------
    # 2. 审批与派工
    # ------------------------------------------------------------------
    async def approve_and_dispatch(self, workorder_id: str, approver: str, role: str,
                                   assignee: Optional[str] = None) -> Dict[str, Any]:
        order = self._load(workorder_id)
        if not order:
            return {"success": False, "error": "工单不存在"}
        if order["status"] != "待审批":
            return {"success": False, "error": f"当前状态 {order['status']} 不可审批"}
        from app.agent.safety import SafetyGuard

        if not SafetyGuard.can_approve(role, order["urgency_level"]):
            self._audit("unauthorized_approval", {"workorder_id": workorder_id, "role": role}, approver)
            return {"success": False, "error": "越权操作：无审批权限，已记录告警",
                    "alert": "UNAUTHORIZED_APPROVAL"}
        if order["inventory"].get("auto_dispatch_blocked"):
            reason = "备件缺件或库存状态未知，阻断自动派工，请先处理调拨/补货"
            self._audit("dispatch_blocked", {"workorder_id": workorder_id, "reason": reason}, approver)
            return {"success": False, "error": reason, "inventory": order["inventory"]}
        assignee = assignee or order.get("assignee")
        if not assignee:
            return {"success": False, "error": "无可用持证技师，需人工指派"}

        eam_result = await self.eam.create_and_dispatch(
            {**order.to_dict(), "assignee": assignee}, operator=approver,
            approval_token=f"APPROVED-BY-{approver}-{int(time.time())}")
        order["approval"] = {"approver": approver, "role": role, "result": "APPROVED",
                             "approved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        order["assignee"] = assignee
        order["eam_order_no"] = eam_result.get("eam_order_no")
        self._transition(order, "已派工", approver, role,
                         f"主管审批通过，派工给 {assignee}；EAM={eam_result.get('eam_order_no')}")
        self._persist(order)
        self.cache.set(f"dispatch:{workorder_id}", {"assignee": assignee, "status": "已派工"}, ttl=600)
        self._audit("approve_and_dispatch", {"workorder_id": workorder_id, "assignee": assignee}, approver)
        return {"success": True, "workorder": self._enrich(order), "eam": eam_result}

    def update_status(self, workorder_id: str, to_status: str, operator: str,
                      role: str, reason: str = "") -> Dict[str, Any]:
        order = self._load(workorder_id)
        if not order:
            return {"success": False, "error": "工单不存在"}
        if to_status not in STATUS_FLOW.get(order["status"], []):
            return {"success": False, "error": f"非法状态流转 {order['status']} → {to_status}"}
        self._transition(order, to_status, operator, role, reason)
        self._persist(order)
        return {"success": True, "workorder": self._enrich(order)}

    # ------------------------------------------------------------------
    # 3. 维修反馈与专家审核
    # ------------------------------------------------------------------
    def submit_feedback(self, workorder_id: str, feedback: Dict[str, Any],
                        operator: str) -> Dict[str, Any]:
        order = self._load(workorder_id)
        if not order:
            return {"success": False, "error": "工单不存在"}
        if order["status"] not in ("已派工", "维修中"):
            return {"success": False, "error": f"当前状态 {order['status']} 不可回填"}
        if order["status"] == "已派工":
            self._transition(order, "维修中", operator, "技师", "开始维修")
        invalid = [k for k in ("actual_fault", "repair_record", "technician_feedback")
                   if not feedback.get(k)]
        if invalid:
            return {"success": False, "error": f"反馈字段缺失：{', '.join(invalid)}"}
        order["feedback"] = {**feedback, "submitted_by": operator,
                             "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        order["expert_review"] = {"status": "PENDING", "reviewer": None}
        self._transition(order, "待审核", operator, "技师", "维修完成，提交专家审核")
        self._persist(order)
        self._audit("submit_feedback", {"workorder_id": workorder_id}, operator)
        return {"success": True, "workorder": self._enrich(order)}

    def expert_review(self, workorder_id: str, reviewer: str, role: str,
                      decision: str, comment: str = "") -> Dict[str, Any]:
        order = self._load(workorder_id)
        if not order:
            return {"success": False, "error": "工单不存在"}
        if role not in ("专家", "安全工程师", "设备部长", "维修主管", "admin"):
            self._audit("unauthorized_review", {"workorder_id": workorder_id, "role": role}, reviewer)
            return {"success": False, "error": "越权操作：无专家审核权限"}
        if order["status"] != "待审核":
            return {"success": False, "error": f"当前状态 {order['status']} 不可审核"}
        if decision not in ("通过", "退回", "驳回"):
            return {"success": False, "error": "审核结论必须为 通过/退回/驳回"}
        mismatch = self._root_cause_mismatch(order)
        order["expert_review"] = {
            "status": decision, "reviewer": reviewer, "comment": comment,
            "reviewed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "agent_vs_actual_mismatch": mismatch,
        }
        if decision == "通过":
            self._transition(order, "已关闭", reviewer, role, f"专家审核通过：{comment}")
            self._persist(order)
            sediment = self.sediment_knowledge(order, reviewer)
            return {"success": True, "workorder": self._enrich(order), "sediment": sediment}
        self._transition(order, "已退回", reviewer, role, f"专家审核{decision}：{comment}")
        self._persist(order)
        return {"success": True, "workorder": self._enrich(order)}

    def _root_cause_mismatch(self, order: Dict[str, Any]) -> bool:
        """实际根因与 Agent 候选不一致时标记，便于 Badcase 治理。"""
        actual = str(order.get("feedback", {}).get("actual_fault", {}).get("confirmed_root_cause", ""))
        candidates = " ".join(str(c.get("candidate", "")) for c in order.get("root_cause", []))
        if not actual or not candidates:
            return False
        keywords = [w for w in re.findall(r"[\u4e00-\u9fa5]{2,}", actual) if len(w) >= 2]
        return not any(k in candidates for k in keywords[:5])

    # ------------------------------------------------------------------
    # 4. 知识沉淀与数据飞轮
    # ------------------------------------------------------------------
    def sediment_knowledge(self, order: Dict[str, Any], reviewer: str) -> Dict[str, Any]:
        feedback = order.get("feedback", {})
        actual = feedback.get("actual_fault", {})
        record = feedback.get("repair_record", {})
        title = f"{order['fault_type']}（工单 {order['workorder_id']} 沉淀）"
        new_case = {
            "case_id": f"CASE-WO-{order['workorder_id'][-6:]}",
            "title": title, "device_id": order["device_id"], "fault_code": order["fault_code"],
            "phenomenon": actual.get("fault_type", order["fault_type"]),
            "root_cause": actual.get("confirmed_root_cause", ""),
            "solution": "；".join(record.get("actual_steps", [])),
            "spares": record.get("actual_spares", []),
            "actual_hours": record.get("actual_hours"),
            "workorder_id": order["workorder_id"], "reviewer": reviewer,
            "source_doc": f"维修沉淀-{order['workorder_id']}.md",
            "knowledge_version": f"kb-{datetime.now().strftime('%Y%m%d%H%M')}",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        missing = [k for k in ("phenomenon", "root_cause", "solution") if not new_case.get(k)]
        if missing:
            self._failure(order, "FIELD_INCOMPLETE", f"缺少字段：{missing}")
            return {"success": False, "reason": "字段不完整，进入异常队列", "missing": missing}
        # 重复检测
        for case in self.kb.cases:
            if (case.get("fault_code") == new_case["fault_code"]
                    and new_case["root_cause"][:20] in str(case.get("root_cause", ""))):
                self._failure(order, "DUPLICATE", "与既有案例重复，未重复入库")
                return {"success": False, "reason": "重复案例，已进入异常队列"}
        # 快照后再增量更新（失败可回滚）
        snapshot = self.snapshot.create("kb-before-sediment", {
            "cases_count": len(self.kb.cases),
            "chunks": {s: len(self.kb.chunk_sets.get(s, [])) for s in ("anchor", "parent_child")},
        })
        try:
            chunk_text = (f"### {title}\n- 故障码：{new_case['fault_code']}\n"
                          f"- 现象：{new_case['phenomenon']}\n"
                          f"- 根本原因：{new_case['root_cause']}\n- 处理方案：{new_case['solution']}\n"
                          f"- 备件：{new_case['spares']}\n")
            chunk = Chunk(
                chunk_id=f"WO-{hashlib.md5(chunk_text.encode()).hexdigest()[:16]}",
                parent_id=None, doc_name=new_case["source_doc"], category="故障案例",
                heading=title, content=chunk_text, chunk_type="anchor", strategy="anchor",
                char_len=len(chunk_text),
                metadata={"source_doc": new_case["source_doc"], "section": title,
                          "fault_codes": [new_case["fault_code"]], "device_type": [order["device_id"]],
                          "has_safety": True, "memory_type": "long_term",
                          "entity_id": new_case["fault_code"], "evidence_type": "MAINTENANCE_RECORD",
                          "knowledge_version": new_case["knowledge_version"]},
            )
            self.kb.stores["anchor"].upsert([chunk.to_dict()])
            self.kb.bm25["anchor"].build(self.kb.stores["anchor"].chunks)
            self.kb.cases.append(new_case)
            self.docs.insert("knowledge_sediment", new_case)
            # 同步写入案例台账，保证服务重启后知识资产页仍可见该沉淀案例
            self.docs.insert("knowledge_cases", {
                "case_id": new_case["case_id"], "title": title, "category": "故障案例",
                "fault_codes": [new_case["fault_code"]], "needs_review": False,
                "workorder_id": new_case["workorder_id"],
                "root_cause": new_case["root_cause"], "created_at": new_case["created_at"],
            })
            # 回归验证：在 Top-20 内确认新案例可被故障码检索到（同码案例可能并列）
            hits = self.kb.search(new_case["fault_code"], "anchor", 20, "bm25")
            regression_ok = any(h.chunk.get("doc_name") == new_case["source_doc"]
                                or h.chunk.get("chunk_id") == chunk.chunk_id for h in hits)
            if not regression_ok:
                raise RuntimeError("回归验证失败：新案例无法检索")
            self._audit("sediment_success", {"workorder_id": order["workorder_id"],
                                             "snapshot": snapshot["version"]}, reviewer)
            return {"success": True, "case": new_case, "snapshot": snapshot,
                    "regression_passed": True}
        except Exception as exc:  # noqa: BLE001 - 失败回滚并进异常队列
            # 回滚：删除本次写入的切片并重建 BM25；案例列表同步回退
            self.kb.stores["anchor"].delete_by_doc(new_case["source_doc"])
            self.kb.bm25["anchor"].build(self.kb.stores["anchor"].chunks)
            self.kb.cases = [c for c in self.kb.cases if c.get("case_id") != new_case["case_id"]]
            self._failure(order, "SEDIMENT_FAILED", str(exc))
            return {"success": False, "reason": f"沉淀失败已回滚：{exc}", "snapshot": snapshot}

    # ------------------------------------------------------------------
    # 存储与工具
    # ------------------------------------------------------------------
    def list_workorders(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.sql.list_workorders(limit)
        return [self._enrich(self._load(r["workorder_id"]) or r) for r in rows]

    def get_workorder(self, workorder_id: str) -> Optional[Dict[str, Any]]:
        order = self._load(workorder_id)
        return self._enrich(order) if order else None

    def _load(self, workorder_id: str) -> Optional[WorkOrder]:
        rows = self.docs.find("workorders", limit=200, workorder_id=workorder_id)
        if not rows:
            return None
        payload = rows[-1]
        field_names = set(WorkOrder.__dataclass_fields__.keys())
        order = WorkOrder(**{k: v for k, v in payload.items() if k in field_names})
        for key, value in payload.items():  # 保留 eam_order_no 等扩展字段
            if key not in field_names:
                setattr(order, key, value)
        return order

    def _persist(self, order: WorkOrder) -> None:
        order.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.sql.upsert_workorder(order.to_dict())
        existing = self.docs.find("workorders", limit=500, workorder_id=order.workorder_id)
        records = [r for r in JsonLite.read_jsonl(self.docs._coll_path("workorders"))
                   if r.get("workorder_id") != order.workorder_id]
        records.append(order.to_dict())
        JsonLite.overwrite_jsonl(self.docs._coll_path("workorders"), records)
        self.cache.set(f"status:{order.workorder_id}", order.status, ttl=600)

    def _transition(self, order: WorkOrder, to_status: str, operator: str, role: str,
                    reason: str) -> None:
        from_status = order.status
        order.history.append({"from": from_status, "to": to_status, "operator": operator,
                              "role": role, "reason": reason,
                              "at": time.strftime("%Y-%m-%d %H:%M:%S")})
        order.status = to_status
        self.sql.log_status(order.workorder_id, from_status, to_status, operator, role,
                            reason, time.strftime("%Y-%m-%d %H:%M:%S"))

    def _enrich(self, order: Any) -> Dict[str, Any]:
        order = order.to_dict() if isinstance(order, WorkOrder) else dict(order)
        order["state_machine"] = {"current": order.get("status"),
                                  "allowed_next": STATUS_FLOW.get(order.get("status"), []),
                                  "flow": list(STATUS_FLOW.keys())}
        return order

    def _failure(self, order: Dict[str, Any], error_type: str, message: str) -> None:
        JsonLite.append_jsonl(self.failure_queue, {
            "workorder_id": order.get("workorder_id"), "error_type": error_type,
            "message": message, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "PENDING_HANDLING",
        })

    def _audit(self, action: str, payload: Dict[str, Any], operator: str) -> None:
        JsonLite.append_jsonl(self.settings.runtime_dir / "logs" / "workorder_audit.jsonl", {
            "action": action, "operator": operator, "payload": payload,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
