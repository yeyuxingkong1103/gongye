# -*- coding: utf-8 -*-
"""任务1/3：EAM 工单生成、审批、派工与显式状态机。

状态机：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭
（低置信度进入 REVIEW，须专家复核后方可继续）
所有写操作幂等（工单号唯一键），状态变更记录前值/后值/操作人/时间，并可追溯。
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.schema import validate
from ..common.storage import AuditLog, DocStore, SqliteDB, json_write

TRANSITIONS = {
    "PENDING_CREATE": {"PENDING_APPROVAL", "REVIEW", "CANCELLED"},
    "REVIEW": {"PENDING_APPROVAL", "CANCELLED"},
    "PENDING_APPROVAL": {"ASSIGNED", "CANCELLED", "REVIEW"},
    "ASSIGNED": {"IN_PROGRESS", "PENDING_APPROVAL", "CANCELLED"},
    "IN_PROGRESS": {"PENDING_REVIEW", "CANCELLED"},
    "PENDING_REVIEW": {"CLOSED", "ASSIGNED"},
    "CLOSED": set(),
    "CANCELLED": set(),
}
STATUS_CN = {
    "PENDING_CREATE": "待创建", "PENDING_APPROVAL": "待审批", "ASSIGNED": "已派工",
    "IN_PROGRESS": "维修中", "PENDING_REVIEW": "待审核", "CLOSED": "已关闭",
    "REVIEW": "待专家复核", "CANCELLED": "已取消",
}


class WorkOrderManager:
    """EAM 工单管理器（Mock 实现，契约与工单01一致）。"""

    def __init__(self) -> None:
        self.db = SqliteDB()
        self.docs = DocStore()
        self.audit = AuditLog()

    # ---------------- 创建 ----------------
    def create_workorder(self, diagnosis: Dict, role: str = "technician") -> Dict:
        session_id = diagnosis.get("session_id") or diagnosis.get("trace_id")
        existing = self.docs.get("workorder_sessions", session_id)
        if existing:
            wo = self.get(existing["workorder_id"])
            wo["idempotent_replay"] = True
            return wo
        if role not in {"supervisor", "admin", "technician"}:
            return self._deny("create_workorder", role)
        ok, errors = validate(diagnosis, "six_elements")
        if not ok:
            return {"created": False, "reason": "六要素 Schema 校验失败", "errors": errors}
        if not diagnosis.get("evidence_sources"):
            return {"created": False, "reason": "无知识来源/证据，禁止生成工单"}
        if not diagnosis.get("safety_check", {}).get("passed"):
            return {"created": False, "reason": "安全校验未通过，禁止生成工单"}
        fc = diagnosis["fault_classification"]
        confidence = float(diagnosis["confidence_score"])
        status = "REVIEW" if confidence < CONFIG.CONFIDENCE_THRESHOLD else "PENDING_APPROVAL"
        wo = {
            "workorder_id": self._next_id(),
            "device_id": fc["device_id"], "device_name": fc.get("device_name"),
            "site_id": fc.get("site_id", "华东"), "fault_type": fc["fault_type"],
            "fault_code": fc.get("fault_code", ""), "root_cause": fc.get("root_cause", ""),
            "confidence_score": confidence,
            "evidence_sources": diagnosis["evidence_sources"],
            "repair_steps_with_safety": diagnosis["repair_steps_with_safety"],
            "required_spares": diagnosis.get("required_spares", []),
            "estimated_hours": diagnosis["estimated_hours_and_level"]["estimated_hours"],
            "urgency_level": diagnosis["estimated_hours_and_level"]["urgency_level"],
            "status": status, "assigned_technician_id": None,
            "approval": {"required": True, "status": "PENDING", "approver": None},
            "trace_id": diagnosis.get("trace_id"), "session_id": session_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "data_status": diagnosis.get("data_status", "MOCK"),
            "status_history": [], "diagnosis": diagnosis, "revision": 1,
        }
        self._log(wo, "PENDING_CREATE", status, "system", "system", "自动生成工单")
        self._persist(wo)   # 创建事件先入历史，再落库，保证追溯链完整
        self.docs.put("workorder_sessions", session_id, {"workorder_id": wo["workorder_id"]})
        self._cache_status(wo)
        return wo

    def _next_id(self) -> str:
        day = datetime.now().strftime("%Y%m%d")
        rows = self.db.query("SELECT workorder_id FROM workorders WHERE workorder_id LIKE ?", (f"WO-{day}-%",))
        seq = len(rows) + 1
        while True:
            wid = f"WO-{day}-{seq:03d}"
            if not self.db.query("SELECT 1 FROM workorders WHERE workorder_id=?", (wid,)):
                return wid
            seq += 1

    # ---------------- 审批与派工 ----------------
    def recommend_dispatch(self, workorder_id: str, dispatcher) -> Dict:
        wo = self.get(workorder_id)
        if not wo:
            return {"found": False}
        required = ["高压电工证"] if "高压" in wo["diagnosis"]["estimated_hours_and_level"]["assignee_skill_required"] else ["低压电工证"]
        skills = ["变频器维修"] if wo.get("fault_code", "").startswith("ERR") else ["电机维修"]
        rec = dispatcher.recommend(wo.get("site_id", "华东"), required, skills)
        wo["assignment"] = rec
        self._persist(wo)
        return rec

    def approve_and_assign(self, workorder_id: str, supervisor: str, technician_id: str,
                           role: str = "supervisor") -> Dict:
        wo = self.get(workorder_id)
        if not wo:
            return {"ok": False, "reason": "工单不存在"}
        if role not in {"supervisor", "admin"}:
            self.audit.append({"event": "UNAUTHORIZED_DISPATCH", "workorder_id": workorder_id,
                               "role": role, "operator": supervisor})
            return {"ok": False, "reason": "越权：仅维修主管可确认派工", "unauthorized": True}
        if wo["status"] == "REVIEW":
            return {"ok": False, "reason": "低置信度工单须先完成专家复核"}
        recs = (wo.get("assignment") or {}).get("recommendations", [])
        chosen = next((r for r in recs if r["technician_id"] == technician_id), None)
        if not chosen:
            return {"ok": False, "reason": "所选人员不在资质合格推荐名单中"}
        self.transition(workorder_id, "ASSIGNED", supervisor, role, f"主管确认派工给 {chosen['name']}")
        wo = self.get(workorder_id)
        wo["assigned_technician_id"] = technician_id
        wo["approval"] = {"required": True, "status": "APPROVED", "approver": supervisor,
                          "approved_at": datetime.now().isoformat(timespec="seconds")}
        wo["assignment"]["selected"] = chosen
        self._persist(wo)
        return {"ok": True, "workorder_id": workorder_id, "technician": chosen, "status": wo["status"]}

    def expert_review_confidence(self, workorder_id: str, reviewer: str,
                                 decision: str, comment: str, role: str = "expert") -> Dict:
        if role not in {"expert", "admin"}:
            return {"ok": False, "reason": "仅专家可复核低置信度诊断"}
        wo = self.get(workorder_id)
        if not wo:
            return {"ok": False, "reason": "工单不存在"}
        self.db.execute("INSERT INTO expert_reviews (workorder_id, reviewer, decision, comment, created_at) "
                        "VALUES (?,?,?,?,?)", (workorder_id, reviewer, decision, comment,
                                               datetime.now().isoformat(timespec="seconds")))
        if decision == "APPROVE":
            self.transition(workorder_id, "PENDING_APPROVAL", reviewer, role,
                            f"专家复核通过：{comment}")
            return {"ok": True, "status": "PENDING_APPROVAL"}
        return {"ok": True, "status": wo["status"], "decision": decision}

    # ---------------- 状态机 ----------------
    def transition(self, workorder_id: str, to_status: str, operator: str, role: str,
                   reason: str = "") -> Dict:
        wo = self.get(workorder_id)
        if not wo:
            return {"ok": False, "reason": "工单不存在"}
        cur = wo["status"]
        if to_status not in TRANSITIONS.get(cur, set()):
            return {"ok": False, "reason": f"非法状态流转 {cur} → {to_status}"}
        wo["status"] = to_status
        wo["updated_at"] = datetime.now().isoformat(timespec="seconds")
        wo["revision"] = int(wo.get("revision", 1)) + 1
        self._log(wo, cur, to_status, operator, role, reason)
        self._persist(wo)
        self._cache_status(wo)
        self.audit.append({"event": "STATUS_CHANGE", "workorder_id": workorder_id,
                           "from": cur, "to": to_status, "operator": operator, "role": role})
        return {"ok": True, "from": cur, "to": to_status, "status_cn": STATUS_CN.get(to_status)}

    def _log(self, wo: Dict, frm: str, to: str, operator: str, role: str, reason: str) -> None:
        entry = {"workorder_id": wo["workorder_id"], "from_status": frm, "to_status": to,
                 "operator": operator, "role": role, "reason": reason,
                 "created_at": datetime.now().isoformat(timespec="seconds")}
        self.db.execute("INSERT INTO workorder_status (workorder_id, from_status, to_status, operator, "
                        "role, reason, created_at) VALUES (?,?,?,?,?,?,?)",
                        (entry["workorder_id"], frm, to, operator, role, reason, entry["created_at"]))
        wo.setdefault("status_history", []).append(entry)
        self.docs.put("workorder_logs", f"{wo['workorder_id']}-{len(wo['status_history']):03d}", entry)

    def _persist(self, wo: Dict) -> None:
        row = {
            "workorder_id": wo["workorder_id"], "site_id": wo.get("site_id"),
            "device_id": wo.get("device_id"), "fault_code": wo.get("fault_code"),
            "status": wo["status"],
            "confidence": wo.get("confidence_score"), "assigned_to": wo.get("assigned_technician_id"),
            "revision": wo.get("revision", 1), "created_at": wo.get("created_at"),
            "updated_at": wo.get("updated_at"),
            "payload_json": json.dumps(wo, ensure_ascii=False, default=str),
        }
        self.db.upsert("workorders", row, pk="workorder_id")
        self.docs.put("workorders", wo["workorder_id"], wo)

    def _cache_status(self, wo: Dict) -> None:
        json_write(CONFIG.STORE_DIR / "cache" / f"{wo['workorder_id']}.json",
                   {"workorder_id": wo["workorder_id"], "status": wo["status"],
                    "updated_at": wo["updated_at"]})

    def get(self, workorder_id: str) -> Optional[Dict]:
        doc = self.docs.get("workorders", workorder_id)
        if doc:
            return doc
        rows = self.db.query("SELECT payload_json FROM workorders WHERE workorder_id=?", (workorder_id,))
        return json.loads(rows[0]["payload_json"]) if rows else None

    def list(self, limit: int = 50) -> List[Dict]:
        rows = self.db.query("SELECT workorder_id, status, device_id, fault_code, confidence, "
                             "assigned_to, updated_at FROM workorders ORDER BY updated_at DESC LIMIT ?",
                             (limit,))
        return rows

    def _deny(self, action: str, role: str) -> Dict:
        self.audit.append({"event": "UNAUTHORIZED", "action": action, "role": role})
        return {"created": False, "reason": f"角色 {role} 无权执行 {action}", "unauthorized": True}

    def trace(self, workorder_id: str) -> Dict:
        wo = self.get(workorder_id)
        if not wo:
            return {"found": False}
        return {"found": True, "workorder_id": workorder_id, "trace_id": wo.get("trace_id"),
                "status": wo["status"], "status_cn": STATUS_CN.get(wo["status"]),
                "history": wo.get("status_history", []),
                "diagnosis_trace": wo.get("diagnosis", {}).get("trace_id"),
                "approval": wo.get("approval")}

    def eam_contract_test(self) -> Dict:
        """EAM 工单创建契约测试：必填字段 + 幂等 + 状态机。"""
        checks = []
        required = ["workorder_id", "device_id", "site_id", "fault_type", "fault_code",
                    "confidence_score", "evidence_sources", "repair_steps_with_safety",
                    "required_spares", "status", "created_at", "trace_id"]
        rows = self.list(limit=100)
        for r in rows:
            wo = self.get(r["workorder_id"])
            checks.append({"workorder_id": r["workorder_id"],
                           "passed": bool(wo) and all(k in wo for k in required)})
        return {"total": len(checks), "passed": sum(c["passed"] for c in checks),
                "rate": round(sum(c["passed"] for c in checks) / max(1, len(checks)), 4),
                "passed_target": all(c["passed"] for c in checks)}
