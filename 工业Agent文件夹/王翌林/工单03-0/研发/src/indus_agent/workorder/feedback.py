# -*- coding: utf-8 -*-
"""任务4：维修结果反馈与专家审核。

红线：未经专家审核的数据不得进入正式知识库；实际根因与 Agent 诊断不一致时
必须显式标记，供模型迭代与 Badcase 治理。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, List

from ..common.config import CONFIG
from ..common.schema import validate
from ..common.storage import AuditLog, DocStore


def _norm(text: str) -> str:
    return re.sub(r"[\s，。；、,.;]", "", str(text or "")).lower()


class FeedbackManager:
    """维修反馈与专家审核工作流。"""

    def __init__(self, workorder_manager) -> None:
        self.wo = workorder_manager
        self.docs = DocStore()
        self.audit = AuditLog()

    def submit(self, workorder_id: str, feedback: Dict, technician_id: str,
               role: str = "technician") -> Dict:
        wo = self.wo.get(workorder_id)
        if not wo:
            return {"ok": False, "reason": "工单不存在"}
        if role not in {"technician", "supervisor", "admin"}:
            return {"ok": False, "reason": "无提交维修反馈权限"}
        if wo.get("assigned_technician_id") and technician_id != wo["assigned_technician_id"] and role == "technician":
            return {"ok": False, "reason": "非本单指派技师，禁止代填反馈"}
        feedback = dict(feedback)
        feedback["workorder_id"] = workorder_id
        ok, errors = validate(feedback, "feedback")
        if not ok:
            return {"ok": False, "reason": "反馈 Schema 校验失败", "errors": errors}
        diag_cause = _norm(wo.get("root_cause", ""))
        actual_cause = _norm(feedback["actual_fault"]["confirmed_root_cause"])
        mismatch = bool(diag_cause and actual_cause and actual_cause not in diag_cause and diag_cause not in actual_cause)
        feedback["expert_review"] = {"status": "PENDING", "reviewer": None,
                                     "mismatch_with_agent": mismatch}
        feedback["submitted_by"] = technician_id
        feedback["submitted_at"] = datetime.now().isoformat(timespec="seconds")
        self.docs.put("feedbacks", workorder_id, feedback)
        self.wo.transition(workorder_id, "PENDING_REVIEW", technician_id, role, "维修完成提交审核")
        self.audit.append({"event": "FEEDBACK_SUBMITTED", "workorder_id": workorder_id,
                           "mismatch": mismatch})
        return {"ok": True, "workorder_id": workorder_id, "mismatch_with_agent": mismatch,
                "status": "PENDING_REVIEW"}

    def expert_review(self, workorder_id: str, reviewer: str, decision: str,
                      comment: str, role: str = "expert") -> Dict:
        if role not in {"expert", "admin"}:
            return {"ok": False, "reason": "仅专家可审核维修结果", "unauthorized": True}
        if decision not in {"APPROVE", "RETURN", "REJECT"}:
            return {"ok": False, "reason": "审核结论非法"}
        wo = self.wo.get(workorder_id)
        if not wo:
            return {"ok": False, "reason": "工单不存在"}
        fb = self.docs.get("feedbacks", workorder_id) or {}
        fb["expert_review"] = {
            "status": {"APPROVE": "APPROVED", "RETURN": "RETURNED", "REJECT": "REJECTED"}[decision],
            "reviewer": reviewer, "comment": comment,
            "reviewed_at": datetime.now().isoformat(timespec="seconds"),
            "mismatch_with_agent": fb.get("expert_review", {}).get("mismatch_with_agent", False),
        }
        self.docs.put("feedbacks", workorder_id, fb)
        if decision == "APPROVE":
            self.wo.transition(workorder_id, "CLOSED", reviewer, role, f"专家审核通过：{comment}")
        elif decision == "RETURN":
            self.wo.transition(workorder_id, "ASSIGNED", reviewer, role, f"退回补充：{comment}")
        self.audit.append({"event": "EXPERT_REVIEW", "workorder_id": workorder_id,
                           "reviewer": reviewer, "decision": decision})
        return {"ok": True, "decision": decision, "status": self.wo.get(workorder_id)["status"],
                "feedback": fb}

    def get(self, workorder_id: str) -> Dict:
        return self.docs.get("feedbacks", workorder_id) or {}

    def can_promote(self, workorder_id: str) -> bool:
        wn = self.wo.get(workorder_id)
        fb = self.get(workorder_id)
        return bool(wn and wn["status"] == "CLOSED" and
                    fb.get("expert_review", {}).get("status") == "APPROVED")
