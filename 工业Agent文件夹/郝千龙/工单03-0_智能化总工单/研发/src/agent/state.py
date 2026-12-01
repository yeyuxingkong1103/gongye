# -*- coding: utf-8 -*-
"""诊断 Agent 的强类型状态定义（LangGraph StateGraph）。

字段覆盖工单 03-3 要求：会话、设备、Query、检索证据、图谱、SCADA、
推理结论、置信度、安全校验、当前节点、人工审核状态，以及步数/工具调用/
交接次数等防死循环控制字段。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class DiagState(TypedDict, total=False):
    # ---------- 会话与输入 ----------
    session_id: str
    trace_id: str
    raw_query: str
    normalized_query: str
    device_id: str
    site_id: str
    user_role: str                 # technician / supervisor / expert / admin
    input_type: str                # text / voice / image

    # ---------- 中间结果 ----------
    entities: Dict[str, List[str]]
    retrieval: Dict[str, Any]      # 混合检索完整响应
    graph: Dict[str, Any]          # 图谱子图
    scada: Dict[str, Any]          # 实时测点与告警
    evidence: List[Dict[str, Any]]
    facts: List[str]
    candidates: List[Dict[str, str]]
    pending_checks: List[str]

    # ---------- 推理与安全 ----------
    fault_classification: Dict[str, Any]
    repair_steps: List[Dict[str, Any]]
    spares: List[Dict[str, Any]]
    estimated: Dict[str, Any]
    confidence: float
    confidence_detail: Dict[str, Any]
    safety: Dict[str, Any]
    injection: Dict[str, Any]

    # ---------- 控制流 ----------
    current_node: str
    need_human_review: bool
    review_reason: str
    human_review: Dict[str, Any]
    steps: int
    tool_calls: int
    handoffs: int
    error: str
    output: Dict[str, Any]
    degraded: List[str]


def new_state(session_id: str, trace_id: str, query: str, device_id: str,
              site_id: str, user_role: str) -> DiagState:
    """构造初始状态。"""
    return DiagState(
        session_id=session_id, trace_id=trace_id, raw_query=query,
        normalized_query=query, device_id=device_id, site_id=site_id,
        user_role=user_role, input_type="text", entities={},
        evidence=[], facts=[], candidates=[], pending_checks=[],
        steps=0, tool_calls=0, handoffs=0, degraded=[],
        human_review={}, need_human_review=False, review_reason="",
        output={}, current_node="init",
    )
