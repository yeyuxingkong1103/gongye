# -*- coding: utf-8 -*-
"""诊断结果 Schema（Pydantic），所有模块输出必须先过此校验。"""
from typing import List, Literal, Dict, Any
from pydantic import BaseModel, Field, field_validator


class Evidence(BaseModel):
    kind: Literal["retrieval", "tool", "case", "kg"]
    ref: str
    content: str
    score: float = Field(ge=0, le=1)


class Candidate(BaseModel):
    fault_code: str
    cause: str
    confidence: float = Field(ge=0, le=1)


class DiagnosisResult(BaseModel):
    session_id: str
    asset_id: str
    symptom: str
    candidates: List[Candidate]
    evidence: List[Evidence]
    need_human: bool
    safety_checks: List[str]
    next_action: str
    confidence: float = Field(ge=0, le=1)

    @field_validator("evidence")
    @classmethod
    def at_least_two(cls, v):
        if len(v) < 2:
            raise ValueError("证据不足：至少需要 2 条证据")
        return v

    @field_validator("candidates")
    @classmethod
    def sorted_by_conf(cls, v):
        return sorted(v, key=lambda c: -c.confidence)


class WorkOrderDraft(BaseModel):
    order_no: str
    session_id: str
    asset_id: str
    priority: Literal["P1", "P2", "P3"]
    safety_brief: str
    spare_parts: List[Dict[str, Any]]
    assignee_group: str
