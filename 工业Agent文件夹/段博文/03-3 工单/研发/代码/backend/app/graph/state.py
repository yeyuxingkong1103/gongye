"""
工单03-3 LangGraph Agent State 定义。

State 是强类型字典，贯穿所有节点；字段覆盖工单要求的：
session_id、设备ID、原始Query、标准化Query、检索证据、图谱结果、SCADA数据、
推理结论、置信度、安全校验结果、当前节点、人工审核状态。
同时记录步数 / 工具调用次数，用于防止无限循环（≤20 步 / ≤15 次）。
"""
from typing import Any, Dict, List, Optional, TypedDict


class AgentState(TypedDict, total=False):
    """诊断 Agent 的共享状态。total=False 允许节点按需增量更新。"""
    # ---- 会话与追踪 ----
    session_id: str
    trace_id: str
    turn: int
    current_node: str
    status: str

    # ---- 输入理解 ----
    raw_query: str
    normalized_query: str
    intent: str
    device_id: str
    device_name: str
    site: str
    component: str
    fault_code: str
    fault_name: str
    symptoms: List[str]
    injection_hits: List[str]

    # ---- 多源证据 ----
    hits: List[Dict[str, Any]]
    memory_hits: List[Dict[str, Any]]
    graph_result: Dict[str, Any]
    scada: Dict[str, Any]
    evidence: List[Dict[str, Any]]
    compressed_hits: List[Dict[str, Any]]
    compression: Dict[str, Any]

    # ---- 推理结论 ----
    candidate_causes: List[Dict[str, Any]]
    confirmed_facts: List[str]
    pending_verification: List[str]
    conflicts: List[str]
    confidence: Dict[str, Any]
    draft_steps: List[Dict[str, Any]]
    summary_text: str
    safety: Dict[str, Any]
    review: Dict[str, Any]
    diagnosis: Dict[str, Any]

    # ---- 运行控制 ----
    mode: str              # single / multi
    scada_mode: str        # normal / fault / off
    auto_review: bool
    step_count: int
    tool_calls: int
    handoffs: int
    errors: List[str]
    resume_count: int


def initial_state(session_id: str, query: str, trace_id: str, device_id: Optional[str] = None,
                  mode: str = "single", scada_mode: str = "normal", auto_review: bool = True) -> AgentState:
    """构造初始状态；device_id 为空时由 NLU 节点自动识别。"""
    return AgentState(
        session_id=session_id, trace_id=trace_id, turn=1, current_node="start",
        status="RUNNING", raw_query=query, normalized_query=query, device_id=device_id or "",
        mode=mode, scada_mode=scada_mode, auto_review=auto_review,
        step_count=0, tool_calls=0, handoffs=0, errors=[], resume_count=0,
    )
