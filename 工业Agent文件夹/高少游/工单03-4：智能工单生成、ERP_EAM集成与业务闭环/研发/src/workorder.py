# -*- coding: utf-8 -*-
"""工单域：Schema 校验、幂等键、7 状态状态机与审计。"""
import hashlib, time
from typing import List, Dict, Any
from pydantic import BaseModel, Field, field_validator

STATES = ["待审核", "待派工", "待接单", "处理中", "待验收", "已关闭", "已驳回"]
TRANSITIONS = {
    "待审核": ["待派工", "已驳回"],
    "待派工": ["待接单"],
    "待接单": ["处理中"],
    "处理中": ["待验收"],
    "待验收": ["已关闭", "处理中"],
    "已驳回": ["待审核"],
    "已关闭": [],
}


class WorkOrder(BaseModel):
    order_no: str
    session_id: str
    asset_id: str
    fault_code: str
    priority: str = Field(pattern="^P[1-3]$")
    safety_brief: str
    spare_parts: List[Dict[str, Any]] = []
    assignee_group: str
    status: str = "待审核"
    idempotency_key: str = ""
    erp_ref: str = ""
    created_at: float = Field(default_factory=time.time)

    @field_validator("safety_brief")
    @classmethod
    def safety_required(cls, v):
        if not v or "LOTO" not in v and "停电" not in v:
            raise ValueError("安全交底缺失")
        return v


class IllegalTransition(Exception):
    pass


def idem_key(session_id, asset_id, fault_code, window_min=10):
    bucket = int(time.time() // (window_min * 60))
    return hashlib.sha256(f"{session_id}|{asset_id}|{fault_code}|{bucket}".encode()).hexdigest()[:32]


class Store:
    def __init__(self):
        self.orders = {}
        self.by_idem = {}
        self.audit = []

    def create(self, payload):
        key = payload.get("idempotency_key") or idem_key(payload["session_id"], payload["asset_id"], payload["fault_code"])
        if key in self.by_idem:
            return self.by_idem[key], True
        wo = WorkOrder(**payload, idempotency_key=key)
        self.orders[wo.order_no] = wo
        self.by_idem[key] = wo
        self.audit.append({"action": "create", "order_no": wo.order_no, "ts": time.time()})
        return wo, False

    def transit(self, order_no, target):
        wo = self.orders[order_no]
        if target not in TRANSITIONS[wo.status]:
            raise IllegalTransition(f"{wo.status} -> {target} 非法")
        self.audit.append({"action": "transit", "order_no": order_no, "from": wo.status, "to": target})
        wo.status = target
        return wo


def state_machine():
    return {"states": STATES, "transitions": TRANSITIONS,
            "edges": sum(len(v) for v in TRANSITIONS.values())}
