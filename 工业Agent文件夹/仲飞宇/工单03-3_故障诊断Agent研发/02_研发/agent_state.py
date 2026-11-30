#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：agent_state.py
用途：定义诊断 Agent 的强类型状态（AgentState）及辅助数据结构。
     对应工单03-3 任务1「StateGraph 强类型 Agent State，12+ 字段」要求。
作者：工业设备故障智能诊断与工单管理Agent 项目组
说明：使用 TypedDict 以便 LangGraph StateGraph 直接作为状态 Schema；
     所有外部数据均可通过 data_status 标记来源（REAL/MOCK/HISTORY）。
"""
from __future__ import annotations

from typing import Any, TypedDict


class EvidenceItem(TypedDict, total=False):
    """单条证据：来自检索/图谱/SCADA，必须可溯源。"""

    source: str            # 来源文档或系统，如 "50个故障案例库.md"
    section: str           # 章节/案例号
    evidence_type: str     # KNOWLEDGE / GRAPH / SCADA / MEMORY / HISTORICAL_CASE
    score: float           # 相关性分数
    content: str           # 证据正文
    data_status: str       # REAL / MOCK / HISTORY
    metric: str            # SCADA 测点名（当 evidence_type=SCADA）
    value: Any             # 测点值
    unit: str              # 单位


class RootCauseItem(TypedDict, total=False):
    """候选根因：区分已确认事实、候选原因、待验证事项。"""

    candidate: str         # 根因描述
    status: str            # CONFIRMED / CANDIDATE / TO_VERIFY
    support: float         # 支持度 0~1
    reason: str            # 判断依据


class TraceSpan(TypedDict, total=False):
    """节点执行轨迹：对应工单 Trace 结构 trace_id/span_id/节点/耗时/状态。"""

    trace_id: str
    span_id: str
    node: str
    start: str
    end: str
    duration_ms: float
    status: str
    tokens: int
    summary: str


class AgentState(TypedDict, total=False):
    """诊断 Agent 全局状态——LangGraph 节点间传递的唯一数据结构。

    字段覆盖工单03-3 任务1 要求的 12 个核心字段：
    session_id / device_id / raw_query / normalized_query / evidence /
    graph_result / scada_data / root_cause / confidence / safety_check /
    current_node / review_status，另加 result / trace 等辅助字段。
    """

    # 会话与输入
    session_id: str            # 会话标识，同时作为 LangGraph thread_id
    device_id: str             # 设备编号
    raw_query: str             # 原始故障描述
    normalized_query: str      # 黑话转写后的标准 Query
    detected_codes: list[str]  # 识别出的故障码（如 ERR04）

    # 多源证据
    evidence: list[EvidenceItem]       # 检索证据
    graph_result: dict[str, Any]       # 图谱查询结果
    scada_data: list[dict[str, Any]]   # SCADA 测点（含 data_status）

    # 推理结论
    root_cause: list[RootCauseItem]    # 候选根因集合
    confidence: float                  # 诊断置信度 0~1
    confidence_basis: str              # 置信度计算依据（可解释）

    # 安全与审核
    safety_check: dict[str, Any]       # 安全校验结果
    injection_detected: bool           # 是否检测到注入攻击
    need_review: bool                  # 是否转人工
    review_status: str                 # PENDING / APPROVED / REJECTED
    reviewer: str                      # 审核人
    review_note: str                   # 审核意见

    # 输出与轨迹
    result: dict[str, Any]    # 最终六字段诊断 JSON
    steps: list[str]          # 已执行节点名
    tool_calls: int           # 工具调用计数（上限 15）
    trace: list[TraceSpan]    # 执行轨迹
    current_node: str         # 当前节点（断点恢复用）
    error: str                # 异常信息（如有）

    # 统计
    total_tokens: int         # Token 消耗统计
    started_at: str           # 开始时间
    ended_at: str             # 结束时间


class StateKeys:
    """状态字段名常量类：避免在节点代码中硬编码字符串导致拼写错误。"""

    SESSION_ID = "session_id"
    DEVICE_ID = "device_id"
    RAW_QUERY = "raw_query"
    NORMALIZED_QUERY = "normalized_query"
    DETECTED_CODES = "detected_codes"
    EVIDENCE = "evidence"
    GRAPH_RESULT = "graph_result"
    SCADA_DATA = "scada_data"
    ROOT_CAUSE = "root_cause"
    CONFIDENCE = "confidence"
    CONFIDENCE_BASIS = "confidence_basis"
    SAFETY_CHECK = "safety_check"
    INJECTION_DETECTED = "injection_detected"
    NEED_REVIEW = "need_review"
    REVIEW_STATUS = "review_status"
    RESULT = "result"
    STEPS = "steps"
    TOOL_CALLS = "tool_calls"
    TRACE = "trace"
    CURRENT_NODE = "current_node"
    ERROR = "error"


def new_initial_state(session_id: str, query: str, device_id: str = "") -> AgentState:
    """工厂函数：创建一个初始状态，填充默认值。

    参数：
        session_id: 会话ID（作为 thread_id 支持断点恢复）
        query: 用户原始故障描述
        device_id: 设备编号（可选）
    返回：
        初始化完成的 AgentState，各列表字段为空、计数为 0。
    """
    return AgentState(
        session_id=session_id,
        device_id=device_id,
        raw_query=query,
        normalized_query=query,
        detected_codes=[],
        evidence=[],
        graph_result={},
        scada_data=[],
        root_cause=[],
        confidence=0.0,
        confidence_basis="",
        safety_check={},
        injection_detected=False,
        need_review=False,
        review_status="PENDING",
        reviewer="",
        review_note="",
        result={},
        steps=[],
        tool_calls=0,
        trace=[],
        current_node="input",
        error="",
        total_tokens=0,
        started_at="",
        ended_at="",
    )
