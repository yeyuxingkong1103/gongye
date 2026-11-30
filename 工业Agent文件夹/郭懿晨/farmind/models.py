"""领域数据模型。

用 dataclass + Enum 表达工业诊断与工单闭环中的核心实体，字段命名与
工单 PDF 中约定的 JSON 契约保持一致，便于直接序列化给外部系统（EAM/ERP）。
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


def now_iso() -> str:
    """统一时间戳格式（秒级 ISO8601）。"""
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def new_id(prefix: str) -> str:
    """生成带业务前缀的唯一 ID。"""
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class FaultLevel(str, Enum):
    """故障紧急等级：P0 最高（安全/停产），P3 最低。"""
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class WorkOrderStatus(str, Enum):
    """工单显式状态机（与工单03-4 一致）。"""
    PENDING_CREATE = "待创建"
    PENDING_APPROVAL = "待审批"
    DISPATCHED = "已派工"
    REPAIRING = "维修中"
    PENDING_REVIEW = "待审核"
    CLOSED = "已关闭"
    CANCELLED = "已取消"


class EvidenceType(str, Enum):
    """证据来源类型，用于区分「真实采集 / 模拟 / 历史知识 / 记忆」。"""
    KNOWLEDGE = "KNOWLEDGE"          # 知识库检索
    HISTORICAL_CASE = "HISTORICAL_CASE"
    SCADA = "SCADA"
    GRAPH = "GRAPH"
    MEMORY = "MEMORY"
    MOCK = "MOCK"


@dataclass
class Document:
    """一份原始文档（解析前的资产）。"""
    doc_id: str
    source: str                 # 相对路径 / 文件名
    category: str               # 制度/故障库/点检标准...
    content: str = ""
    page: int = 0
    section: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Chunk:
    """知识切块：向量库/图谱的最小检索单元。"""
    chunk_id: str
    doc_id: str
    source: str                 # 源文件名，用于溯源
    section: str                # 章节/案例号
    content: str
    page: int = 0
    parent_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    version: int = 1

    # 记忆底座字段（工单03-1 要求）
    memory_type: str = "long_term"
    entity_id: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Chunk":
        return cls(**data)


@dataclass
class FaultCase:
    """五段式故障案例（现象→排查→根因→方案→预防）。"""
    case_id: str
    category: str
    title: str
    phenomenon: str
    steps: List[str] = field(default_factory=list)
    root_cause: str = ""
    solution: str = ""
    prevention: str = ""
    fault_code: Optional[str] = None
    spare_part: Optional[str] = None
    safety_required: bool = False
    source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScadaReading:
    """SCADA 单个测点的实时读数。"""
    xid: str
    metric: str
    value: Optional[float]
    unit: str = ""
    timestamp: str = field(default_factory=now_iso)
    quality: str = "GOOD"          # GOOD / BAD / STALE
    data_status: str = "MOCK"      # REAL / MOCK / HISTORY
    threshold: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Evidence:
    """诊断证据条目（可溯源）。"""
    source: str
    section: str = ""
    content: str = ""
    score: float = 0.0
    evidence_type: str = EvidenceType.KNOWLEDGE.value
    data_status: str = "MOCK"
    trace_id: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DiagnosisResult:
    """诊断 Agent 的六要素结构化输出（工单03-3 强制 JSON）。"""
    fault_classification: Dict[str, Any] = field(default_factory=dict)
    confidence_score: float = 0.0
    evidence_sources: List[Dict[str, Any]] = field(default_factory=list)
    repair_steps_with_safety: List[Dict[str, Any]] = field(default_factory=list)
    required_spares: List[Dict[str, Any]] = field(default_factory=list)
    estimated_hours_and_level: Dict[str, Any] = field(default_factory=dict)
    # 辅助字段
    session_id: str = ""
    need_human_review: bool = False
    safety_passed: bool = True
    safety_issues: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self, ensure_ascii: bool = False) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=ensure_ascii, indent=2)

    def validate_six_elements(self) -> List[str]:
        """校验六要素是否齐全，返回缺失字段列表（空表示合规）。"""
        missing = []
        if not self.fault_classification:
            missing.append("fault_classification")
        if not isinstance(self.confidence_score, (int, float)) or self.confidence_score <= 0:
            missing.append("confidence_score")
        if not self.evidence_sources:
            missing.append("evidence_sources")
        if not self.repair_steps_with_safety:
            missing.append("repair_steps_with_safety")
        if not self.required_spares:
            missing.append("required_spares")
        if not self.estimated_hours_and_level:
            missing.append("estimated_hours_and_level")
        return missing


@dataclass
class WorkOrder:
    """标准维修工单（工单03-4）。"""
    workorder_id: str
    device_id: str
    site_id: str
    fault_type: str
    fault_code: str = ""
    status: str = WorkOrderStatus.PENDING_CREATE.value
    confidence_score: float = 0.0
    evidence_sources: List[Dict[str, Any]] = field(default_factory=list)
    repair_steps_with_safety: List[Dict[str, Any]] = field(default_factory=list)
    required_spares: List[Dict[str, Any]] = field(default_factory=list)
    estimated_hours: float = 0.0
    urgency_level: str = FaultLevel.P2.value
    assignee: Optional[str] = None
    assignee_skill_required: str = ""
    approval: Dict[str, Any] = field(default_factory=dict)
    state_log: List[Dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict:
        return asdict(self)

    def log_state(self, old: str, new: str, operator: str, note: str = "") -> None:
        """记录一次状态流转（变更前/后值、操作人、时间）。"""
        self.state_log.append({
            "from": old, "to": new, "operator": operator,
            "note": note, "timestamp": now_iso(),
        })
