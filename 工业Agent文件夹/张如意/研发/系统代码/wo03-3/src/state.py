"""工单03-3 强类型 State 与证据/数据分级常量。

langgraph 本环境因 langgraph_sdk -> websockets.asyncio 依赖冲突无法 import，
故 workflow.py 提供等价状态机（节点/条件分支/Checkpointer/interrupt），
State 定义仍按 LangGraph TypedDict 强类型约定编写，可直接迁移到 StateGraph。
"""
from __future__ import annotations

from typing import Any, TypedDict

# 数据分级（宪法 4.3）
REAL_KB = "REAL_KB"
MOCK = "MOCK"
HISTORICAL_CASE = "HISTORICAL_CASE"
DATA_STATUS = (REAL_KB, MOCK, HISTORICAL_CASE)

# 来源类型（宪法 4.3）：历史记忆不得当当前证据
KNOWLEDGE = "KNOWLEDGE"
MEMORY = "MEMORY"
SOURCE_TYPE = (KNOWLEDGE, MEMORY)

# 证据三分类（工单任务3）
CONFIRMED = "confirmed"
CANDIDATE = "candidate"
TO_VERIFY = "to_verify"
EVIDENCE_STATUS = (CONFIRMED, CANDIDATE, TO_VERIFY)

# 强约束
CONFIDENCE_THRESHOLD = 0.75   # 与 common.config 保持一致（此处镜像，避免循环导入）
MAX_STEPS = 20                # 最大执行步数
MAX_TOOL_CALLS = 15           # 最大工具调用数
MAX_HANDOFF = 8               # 多 Agent 交接上限（进阶项，保留常量）
DEFAULT_DEVICE_ID = "EQ-PORT-CRANE-03"


class Evidence(TypedDict, total=False):
    evidence_id: str
    content: str
    source: str
    section: str
    data_status: str          # REAL_KB / MOCK / HISTORICAL_CASE
    source_type: str          # KNOWLEDGE / MEMORY
    status: str               # confirmed / candidate / to_verify
    relevance: float
    graph_link: float
    metric: str
    value: Any
    unit: str
    quality: str
    reason: str


class DiagnosticState(TypedDict, total=False):
    """LangGraph StateGraph 等价强类型 State（用户要求的 12 个字段全部具备）。"""
    session_id: str
    device_id: str
    query: str
    normalized_query: str
    evidence: list[Evidence]
    graph: dict
    scada: dict
    conclusion: dict
    confidence: float
    confidence_detail: dict
    safety_check: dict
    current_node: str
    human_review: dict
    # 治理/可追溯扩展字段
    steps: int
    tool_calls: int
    trace_id: str
    spans: list[dict]
    injection: dict
    diagnosis_json: dict
    schema_report: dict
    status: str                # completed / interrupted / forced_human
    cost: dict


STATE_FIELDS = tuple(DiagnosticState.__annotations__)
REQUIRED_STATE_FIELDS = (
    "session_id", "device_id", "query", "normalized_query", "evidence", "graph",
    "scada", "conclusion", "confidence", "safety_check", "current_node", "human_review",
)


def new_state(session_id: str, query: str, device_id: str = DEFAULT_DEVICE_ID) -> DiagnosticState:
    return DiagnosticState(
        session_id=session_id,
        device_id=device_id,
        query=query,
        normalized_query="",
        evidence=[],
        graph={},
        scada={},
        conclusion={},
        confidence=0.0,
        confidence_detail={},
        safety_check={},
        current_node="input",
        human_review={},
        steps=0,
        tool_calls=0,
        trace_id="",
        spans=[],
        injection={},
        diagnosis_json={},
        schema_report={},
        status="running",
        cost={},
    )
