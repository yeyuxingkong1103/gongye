"""工单03-4：智能工单生成、ERP/EAM集成、状态机与数据飞轮。

状态机：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭
工程红线：工单号唯一键幂等；未审批不得写 EAM；缺件预警+跨仓调拨草稿；
          未授权不得扣减库存/正式调拨/派工。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import INDEX_DIR, STATE_DIR, AGENT
from .tools import match_technicians, eam_create_workorder
from .utils import short_hash, iso_now, append_jsonl, dump_jsonl

WO_MAIN = INDEX_DIR / "workorders.json"
WO_LOG = INDEX_DIR / "workorder_state_log.jsonl"
FLYWHEEL_QUEUE = INDEX_DIR / "flywheel_queue.jsonl"

VALID_TRANSITIONS = {
    "DRAFT": ["PENDING_APPROVAL"],
    "PENDING_APPROVAL": ["DISPATCHED", "REJECTED"],
    "DISPATCHED": ["IN_PROGRESS"],
    "IN_PROGRESS": ["PENDING_REVIEW"],
    "PENDING_REVIEW": ["CLOSED", "REWORK"],
    "REWORK": ["IN_PROGRESS"],
    "REJECTED": ["DRAFT"],
    "CLOSED": [],
}


@dataclass
class WorkOrder:
    workorder_id: str
    diagnosis: dict
    status: str = "DRAFT"
    assignee: dict | None = None
    approved_by: str | None = None
    spares: list[dict] = field(default_factory=list)
    shortage_alerts: list[dict] = field(default_factory=list)
    transfer_drafts: list[dict] = field(default_factory=list)
    created_at: str = field(default_factory=iso_now)
    history: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


class WorkOrderManager:
    """工单主数据（MySQL 语义）+ 状态缓存（Redis 语义）+ 全文日志（MongoDB 语义）。"""

    def __init__(self):
        self.store: dict[str, dict] = json.loads(WO_MAIN.read_text(encoding="utf-8")) if WO_MAIN.exists() else {}

    def _persist(self):
        WO_MAIN.write_text(json.dumps(self.store, ensure_ascii=False, indent=2), encoding="utf-8")

    def _transition(self, wo: dict, new_status: str, operator: str, note: str = ""):
        old = wo["status"]
        if new_status not in VALID_TRANSITIONS.get(old, []):
            raise ValueError(f"非法状态流转：{old} → {new_status}")
        ev = {"event_id": short_hash(wo["workorder_id"] + old + new_status + str(time.time()), 12),
              "workorder_id": wo["workorder_id"], "from": old, "to": new_status,
              "operator": operator, "note": note, "time": iso_now()}
        wo["status"] = new_status
        wo["history"].append(ev)
        append_jsonl(WO_LOG, ev)   # 状态变更留痕：变更前后值/操作人/时间
        return ev

    def generate(self, diagnosis: dict, role: str = "agent") -> dict:
        """承接诊断 Agent 6 要素 JSON，生成标准工单（幂等）。"""
        device = diagnosis.get("fault_classification", {}).get("device_id", "EQ-UNKNOWN")
        key = short_hash(json.dumps(diagnosis, ensure_ascii=False, sort_keys=True), 16)
        wo_id = f"WO-{time.strftime('%Y%m%d')}-{key[:6].upper()}"
        if wo_id in self.store:
            return {"idempotent_hit": True, "workorder": self.store[wo_id]}
        spares = diagnosis.get("required_spares", [])
        shortage = [s for s in spares if s.get("stock_status") == "SHORTAGE"
                    or (s.get("local_stock") is not None and s.get("local_stock", 0) <= 0)]
        drafts = [{
            "from_site": "South_China", "to_site": diagnosis.get("site_id", "East_China"),
            "part_no": s["part_no"], "eta_days": (s.get("cross_warehouse") or [{}])[0].get("eta_days"),
            "status": "DRAFT", "note": "未经授权不得提交正式跨仓调拨",
        } for s in shortage if s.get("cross_warehouse")]
        wo = WorkOrder(
            workorder_id=wo_id, diagnosis=diagnosis, spares=spares,
            shortage_alerts=[{"part_no": s["part_no"], "message": "备件缺失预警"} for s in shortage],
            transfer_drafts=drafts,
        )
        wo.history.append({"event_id": short_hash(wo_id + "CREATE", 12),
                           "from": None, "to": "DRAFT", "operator": role, "time": iso_now()})
        self.store[wo_id] = wo.to_dict()
        self._persist()
        return {"idempotent_hit": False, "workorder": self.store[wo_id]}

    def recommend(self, wo_id: str) -> list[dict]:
        wo = self.store.get(wo_id)
        if not wo:
            return []
        skill = wo["diagnosis"].get("estimated_hours_and_level", {}).get("assignee_skill_required", "")
        return match_technicians(skill, "East_China")

    async def approve_and_dispatch(self, wo_id: str, supervisor: str,
                                   approver_role: str = "repair_supervisor") -> dict:
        """主管审批 + EAM 写操作（未授权直接拒绝）。"""
        wo = self.store.get(wo_id)
        if not wo:
            return {"error": "工单不存在"}
        if wo["status"] != "DRAFT":
            return {"error": f"当前状态 {wo['status']} 不可审批"}
        required = wo["diagnosis"].get("human_review", {})
        if required.get("required") and required.get("status") not in ("APPROVED", "AUTO"):
            return {"blocked": True, "reason": "低置信度/高风险诊断未经专家确认，不得派工"}
        if any(a.get("message") for a in wo["shortage_alerts"]) and any(not t.get("eta_days") for t in wo["transfer_drafts"]):
            return {"blocked": True, "reason": "备件缺失且无可用跨仓来源，禁止自动派工"}
        self._transition(wo, "PENDING_APPROVAL", "agent", "提交主管审批")
        result = await eam_create_workorder(wo, approver_role)
        if not result.get("created"):
            return result
        wo["approved_by"] = supervisor
        rec = self.recommend(wo_id)
        wo["assignee"] = rec[0] if rec else None
        self._transition(wo, "DISPATCHED", supervisor, f"派工给 {wo['assignee']['name'] if wo['assignee'] else '待定'}")
        self._persist()
        return {"created": True, "workorder": wo, "recommendations": rec}

    def advance(self, wo_id: str, new_status: str, operator: str, note: str = "") -> dict:
        wo = self.store.get(wo_id)
        if not wo:
            return {"error": "工单不存在"}
        try:
            ev = self._transition(wo, new_status, operator, note)
        except ValueError as e:
            return {"error": str(e)}
        if new_status == "CLOSED":
            self._enqueue_flywheel(wo)
        self._persist()
        return {"event": ev, "status": new_status}

    def _enqueue_flywheel(self, wo: dict):
        """未审核数据不得进正式知识库：先入异常/待复核队列。"""
        row = {
            "workorder_id": wo["workorder_id"],
            "actual_fault": wo["diagnosis"].get("fault_classification", {}),
            "agent_diagnosis": wo["diagnosis"].get("fault_classification", {}).get("root_cause"),
            "review_status": "PENDING",
            "expert_review": {"status": "PENDING", "reviewer": None},
            "needs_review": True,
            "queued_at": iso_now(),
            "note": "须经专家审核+脱敏后方可增量入库",
        }
        append_jsonl(FLYWHEEL_QUEUE, row)

    def flywheel_review(self, workorder_id: str, expert: str, decision: str = "APPROVED") -> dict:
        rows = [json.loads(l) for l in FLYWHEEL_QUEUE.read_text(encoding="utf-8").splitlines() if l.strip()] if FLYWHEEL_QUEUE.exists() else []
        for r in rows:
            if r["workorder_id"] == workorder_id:
                r["review_status"] = decision
                r["expert_review"] = {"status": decision, "reviewer": expert, "time": iso_now()}
                r["needs_review"] = decision != "APPROVED"
                break
        else:
            return {"error": "工单不在飞轮队列"}
        dump_jsonl(FLYWHEEL_QUEUE, rows)
        return {"workorder_id": workorder_id, "decision": decision,
                "next": "脱敏→增量更新向量库/图谱→生成新Golden样本→回归评测" if decision == "APPROVED" else "退回异常队列"}
