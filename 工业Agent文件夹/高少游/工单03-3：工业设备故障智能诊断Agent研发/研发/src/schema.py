# -*- coding: utf-8 -*-
"""诊断输出 Schema。"""
from typing import List
from pydantic import BaseModel, Field, field_validator


class Evidence(BaseModel):
    kind: str
    ref: str
    content: str
    score: float = Field(ge=0, le=1)
    degraded: bool = False


class Candidate(BaseModel):
    fault_code: str
    cause: str
    confidence: float = Field(ge=0, le=1)


class Diagnosis(BaseModel):
    session_id: str
    asset_id: str
    symptom: str
    candidates: List[Candidate]
    evidence: List[Evidence]
    confidence: float = Field(ge=0, le=1)
    need_human: bool
    next_action: str
    safety: dict

    @field_validator("evidence")
    @classmethod
    def need_two(cls, v):
        if len(v) < 2:
            raise ValueError("至少 2 条证据")
        return v
