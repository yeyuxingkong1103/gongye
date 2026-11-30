#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单03-4数据模型 —— 03-3诊断载荷、14字段标准工单、维修反馈、审核、校验结果。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：字段定义严格对应扫描件任务1的核心字段表。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# 扫描件规定的 14 个标准工单字段（顺序即 Schema 顺序）
WORKORDER_FIELDS: list[str] = [
    "workorder_id", "device_id", "site_id", "fault_classification", "fault_code",
    "confidence_score", "evidence_sources", "repair_steps_with_safety", "required_spares",
    "estimated_hours", "urgency_level", "assignee_skills_required", "approval_status",
    "workorder_status",
]


@dataclass
class ValidationResult:
    """校验结果：是否通过 + 失败原因列表。"""
    ok: bool
    errors: list[str] = field(default_factory=list)

    def add(self, message: str) -> None:
        """追加一条错误并自动把 ok 置为 False。"""
        self.errors.append(message)
        self.ok = False


@dataclass
class DiagnosisPayload:
    """承接 03-3 诊断 Agent 输出的结构化 JSON。"""
    diagnosis_id: str
    device_id: str
    site_id: str
    fault_classification: str
    fault_code: str
    confidence_score: float
    evidence_sources: list[str]
    repair_steps_with_safety: list[str]
    required_spares: list[str]
    estimated_hours: float
    urgency_level: str
    safety_warnings: list[str] = field(default_factory=list)
    assignee_skills_required: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DiagnosisPayload":
        """从诊断 JSON 构造载荷；缺失字段用默认值以便后续统一拦截。"""
        return cls(
            diagnosis_id=str(raw.get("diagnosis_id", "")),
            device_id=str(raw.get("device_id", "")),
            site_id=str(raw.get("site_id", "")),
            fault_classification=str(raw.get("fault_classification", "")),
            fault_code=str(raw.get("fault_code", "")),
            confidence_score=float(raw.get("confidence_score", 0.0) or 0.0),
            evidence_sources=list(raw.get("evidence_sources") or []),
            repair_steps_with_safety=list(raw.get("repair_steps_with_safety") or []),
            required_spares=list(raw.get("required_spares") or []),
            estimated_hours=float(raw.get("estimated_hours", 0.0) or 0.0),
            urgency_level=str(raw.get("urgency_level", "")),
            safety_warnings=list(raw.get("safety_warnings") or []),
            assignee_skills_required=list(raw.get("assignee_skills_required") or []),
        )

    def validate(self) -> ValidationResult:
        """三类拦截：诊断不完整 / 证据缺失 / 安全校验失败。"""
        result = ValidationResult(ok=True)
        # 拦截一：诊断核心字段不完整
        required = ["diagnosis_id", "device_id", "site_id", "fault_classification",
                    "fault_code", "urgency_level"]
        for name in required:
            if not getattr(self, name):
                result.add(f"ERR_INCOMPLETE_DIAGNOSIS: 缺少 {name}")
        if not 0.0 <= self.confidence_score <= 1.0:
            result.add("ERR_INCOMPLETE_DIAGNOSIS: confidence_score 超出 [0,1]")
        if self.estimated_hours <= 0:
            result.add("ERR_INCOMPLETE_DIAGNOSIS: estimated_hours 必须大于 0")
        if self.urgency_level not in {"P0", "P1", "P2"}:
            result.add("ERR_INCOMPLETE_DIAGNOSIS: urgency_level 必须是 P0/P1/P2")
        # 拦截二：证据源缺失
        if not self.evidence_sources:
            result.add("ERR_MISSING_EVIDENCE: 证据源为空")
        # 拦截三：安全校验失败（维修步骤与安全警告缺一不可）
        if not self.repair_steps_with_safety:
            result.add("ERR_SAFETY_CHECK_FAILED: 维修步骤为空")
        if not self.safety_warnings:
            result.add("ERR_SAFETY_CHECK_FAILED: 安全警告为空")
        return result


@dataclass
class Workorder:
    """标准化工单：14 字段 + 审计辅助字段。"""
    data: dict[str, Any]
    idempotency_key: str = ""
    operator: str = ""
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """返回可 JSON 序列化的工单字典。"""
        return dict(self.data)

    def field_count(self) -> int:
        """校验 14 标准字段是否齐全。"""
        return sum(1 for key in WORKORDER_FIELDS if key in self.data)


@dataclass
class FeedbackRecord:
    """维修结果反馈：实际故障 / 步骤 / 照片 / 备件 / 耗时 / 试运行。"""
    workorder_id: str
    actual_fault: dict[str, Any]
    repair_record: dict[str, Any]
    technician_feedback: str = ""
    status: str = "PENDING"

    def validate(self) -> ValidationResult:
        """必填字段完整性校验。"""
        result = ValidationResult(ok=True)
        if not self.workorder_id:
            result.add("缺少 workorder_id")
        if not self.actual_fault.get("fault_type"):
            result.add("缺少实际故障类型")
        if not self.repair_record.get("actual_steps"):
            result.add("缺少实际维修步骤")
        if "actual_hours" not in self.repair_record:
            result.add("缺少实际维修耗时")
        if "trial_run" not in self.repair_record:
            result.add("缺少设备试运行结果")
        return result

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return asdict(self)


@dataclass
class ExpertReview:
    """专家审核结论：通过 / 退回 / 补充 / 驳回。"""
    workorder_id: str
    decision: str
    reviewer: str
    comment: str = ""
    root_cause_consistent: bool = True

    def is_approved(self) -> bool:
        """仅 APPROVE 且根因一致的数据允许进入知识库。"""
        return self.decision == "APPROVE" and self.root_cause_consistent
