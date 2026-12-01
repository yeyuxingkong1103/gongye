# -*- coding: utf-8 -*-
"""强类型 Agent State（LangGraph StateGraph）。

字段覆盖验收要求：session_id / 设备 / 原始 Query / 标准化 Query / 检索证据 /
图谱结果 / SCADA 数据 / 推理结论 / 置信度 / 安全校验 / 当前节点 / 人工审核状态，
并额外记录步数、工具调用数、记忆、Trace 与预算标记。
"""
from __future__ import annotations

import copy
import operator
from typing import Annotated, Any, Dict, List, TypedDict


class DiagnosisState(TypedDict, total=False):
    # 会话与设备
    """强类型 Agent State（LangGraph StateGraph）；集中维护该职责的数据与行为。"""
    session_id: str
    thread_id: str
    device_id: str
    user_role: str
    # 输入与理解
    raw_query: str
    sanitized_query: str
    normalized_query: str
    intent: Dict[str, Any]
    entities: Dict[str, Any]
    injections: List[Dict[str, Any]]
    permission: Dict[str, Any]
    ocr_text: str
    query_metadata: Dict[str, Any]
    # 三类记忆
    memory: Dict[str, Any]
    memory_hits: List[Dict[str, Any]]
    # 多源证据
    evidence: List[Dict[str, Any]]
    rag_hits: List[Dict[str, Any]]
    graph_result: Dict[str, Any]
    rag_cost: Dict[str, Any]
    scada: Dict[str, Any]
    fused: Dict[str, Any]
    # 结论
    diagnosis: Dict[str, Any]
    confidence: Dict[str, Any]
    safety: Dict[str, Any]
    review: Dict[str, Any]
    review_required: bool
    # 流程控制
    current_node: str
    node_history: Annotated[List[Dict[str, Any]], operator.add]
    steps: int
    tool_calls: int
    max_steps: int
    max_tool_calls: int
    budget_exceeded: bool
    regen_count: int
    errors: Annotated[List[Dict[str, Any]], operator.add]
    # 输出
    output: Dict[str, Any]
    final_status: str
    trace_id: str
    data_sources: Dict[str, Any]
    cache_hit: bool
    cached_output: Dict[str, Any]
    prompt_stats: Dict[str, Any]
    # 多 Agent 扩展
    handoffs: List[Dict[str, Any]]
    handoff_count: int
    agents: Dict[str, Any]
    supervisor: Dict[str, Any]


class ReviewDecision(TypedDict, total=False):
    """强类型 Agent State（LangGraph StateGraph）；集中维护该职责的数据与行为。"""
    reviewer: str
    role: str
    approved: bool
    comment: str
    modified_content: str
    reviewed_at: str
    status: str


INITIAL_DEFAULTS: Dict[str, Any] = {
    "session_id": "", "device_id": "", "user_role": "technician",
    "raw_query": "", "sanitized_query": "", "normalized_query": "",
    "intent": {}, "entities": {}, "injections": [], "permission": {},
    "query_metadata": {}, "ocr_text": "",
    "memory": {}, "memory_hits": [], "evidence": [], "rag_hits": [],
    "graph_result": {}, "rag_cost": {}, "scada": {}, "fused": {}, "diagnosis": {},
    "confidence": {}, "safety": {}, "review": {}, "review_required": False,
    "current_node": "START", "node_history": [], "steps": 0, "tool_calls": 0,
    "max_steps": 20, "max_tool_calls": 15, "budget_exceeded": False,
    "regen_count": 0, "errors": [], "output": {}, "final_status": "RUNNING",
    "trace_id": "", "data_sources": {}, "handoffs": [], "handoff_count": 0,
    "agents": {}, "supervisor": {}, "cache_hit": False, "cached_output": {},
    "prompt_stats": {},
}


def new_state(**kwargs) -> DiagnosisState:
    # 深拷贝默认值，避免多个会话共享同一 list/dict 造成跨会话污染
    state: Dict[str, Any] = copy.deepcopy(INITIAL_DEFAULTS)
    state.update({k: v for k, v in kwargs.items() if v is not None})
    state["max_steps"] = int(state.get("max_steps") or 20)
    state["max_tool_calls"] = int(state.get("max_tool_calls") or 15)
    return state  # type: ignore[return-value]
