"""诊断 Agent 状态定义（LangGraph State）。"""
from __future__ import annotations

from typing import Annotated, TypedDict


def _append(left: list | None, right: list | None) -> list:
    """列表累加 reducer（供 LangGraph 合并节点返回的 trace/errors）。"""
    return (left or []) + (right or [])


try:
    from langgraph.graph.message import add_messages  # noqa: F401  type: ignore
except Exception:  # langgraph 未安装时兜底
    def add_messages(left, right):  # type: ignore[no-redef]
        return (left or []) + (right or [])


class AgentState(TypedDict, total=False):
    session_id: str
    query: str
    intent: str
    rewritten_query: str
    retrieval_result: dict | None
    scada: dict | None
    erp_stock: dict | None
    evidence_context: str
    diagnosis: dict | None
    safety_check: dict
    confidence: float
    needs_human: bool
    workorder_draft: dict | None
    dispatch_result: dict | None
    trace: Annotated[list[dict], _append]   # 节点返回 {"trace": [node_trace]} → 累加
    errors: Annotated[list[str], _append]
    final_answer: dict | None
    config: str          # single | multi
