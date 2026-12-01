"""工单数据 schema（工单03-4）。"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

# 工单状态机：已派工 → 已接单 → 处理中 → 已验收 → 已归档
STATUS_CREATED = "created"          # 已创建（草稿）
STATUS_DISPATCHED = "dispatched"    # 已派工
STATUS_ACCEPTED = "accepted"        # 已接单
STATUS_IN_PROGRESS = "in_progress"  # 处理中
STATUS_COMPLETED = "completed"      # 已完工
STATUS_VERIFIED = "verified"        # 已验收
STATUS_ARCHIVED = "archived"        # 已归档（知识沉淀完成）
STATUS_HUMAN_REVIEW = "human_review"  # 转人工审核

ALL_STATUSES = [STATUS_CREATED, STATUS_DISPATCHED, STATUS_ACCEPTED,
                STATUS_IN_PROGRESS, STATUS_COMPLETED, STATUS_VERIFIED,
                STATUS_ARCHIVED, STATUS_HUMAN_REVIEW]


@dataclass
class TimelineEvent:
    status: str
    at: str
    by: str = "system"
    note: str = ""


@dataclass
class SparePart:
    part_no: str
    name: str = ""
    qty: int = 1
    stock: int | None = None
    warehouse: str | None = None


@dataclass
class WorkOrder:
    workorder_id: str
    title: str
    fault_description: str = ""
    fault_code: str | None = None
    device: str | None = None
    root_cause: str | None = None
    diagnosis_confidence: float | None = None
    repair_steps: list[str] = field(default_factory=list)
    estimated_hours: float = 4.0
    spare_parts: list[dict] = field(default_factory=list)
    safety_loto_enforced: bool = False
    needs_human_review: bool = False
    high_risk: bool = False
    scada_alarm: str | None = None
    source: str = "agent_auto"
    status: str = STATUS_CREATED
    area: str | None = None
    engineer: str | None = None
    engineer_id: str | None = None
    expert_review: dict = field(default_factory=lambda: {"required": False, "status": "pending",
                                                          "reviewer": None, "comment": ""})
    timeline: list[dict] = field(default_factory=list)
    resolution: dict | None = None   # 完工回填：实际根因/处置/结果
    created_at: str = field(default_factory=lambda: _now())
    updated_at: str = field(default_factory=lambda: _now())
    session_id: str | None = None
    query: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> WorkOrder:
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
