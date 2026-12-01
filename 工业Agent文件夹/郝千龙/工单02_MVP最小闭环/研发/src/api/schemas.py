# -*- coding: utf-8 -*-
"""HTTP 接口数据契约（Pydantic v2）。

所有请求/响应字段与 docs/02_接口文档.md 一一对应，禁止接口漂移。
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

Role = Literal["technician", "supervisor", "expert", "admin"]


class DiagnoseRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000, description="故障描述/黑话")
    session_id: str = Field("default", max_length=64)
    device_id: str = Field("EQ-PORT-CRANE-03", max_length=64)
    site_id: str = Field("East_China", max_length=64)
    user_role: Role = "technician"
    input_type: Literal["text", "voice", "image"] = "text"
    agent_mode: Literal["single", "multi"] = Field(
        "single", description="single=单体 11 节点；multi=Supervisor+3 专家 Handoff")

    @field_validator("query")
    @classmethod
    def query_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query 不能为空")
        return value.strip()


class ReviewRequest(BaseModel):
    reviewer: str = Field(..., max_length=64)
    role: Role = "supervisor"
    approved: bool
    comment: str = Field("", max_length=500)


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(3, ge=1, le=20)
    scheme: Literal["fixed", "anchor", "parent_child"] = "anchor"


class WorkOrderCreateRequest(BaseModel):
    diagnosis: Dict[str, Any]
    device_id: str
    site_id: str = "East_China"
    operator: str
    operator_role: Role = "supervisor"
    urgency_level: Optional[str] = None
    approved_by: Optional[str] = None


class WorkOrderActionRequest(BaseModel):
    operator: str
    role: Role = "supervisor"
    reason: str = ""
    target: Optional[str] = Field(None, description="状态流转目标")


class FeedbackRequest(BaseModel):
    operator: str
    actual_root_cause: str = Field(..., min_length=4)
    resolution: str = Field(..., min_length=4)
    parts_used: List[str] = Field(default_factory=list)


class KnowledgeReviewRequest(BaseModel):
    proposal_id: str
    reviewer: str
    role: Role = "expert"
    approve: bool
    comment: str = ""


class RollbackRequest(BaseModel):
    version: str
    operator: str
    role: Role = "admin"


class DiagnoseResponse(BaseModel):
    ok: bool = True
    trace_id: str
    need_human_review: bool
    elapsed_ms: float
    result: Dict[str, Any]
    trace: Dict[str, Any]
    agent_mode: Literal["single", "multi"] = "single"
    handoff_count: int = 0
    handoffs: List[Dict[str, Any]] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    ok: bool = False
    error: str
    detail: Optional[Any] = None
