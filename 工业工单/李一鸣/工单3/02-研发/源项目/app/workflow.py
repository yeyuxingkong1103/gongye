"""A LangGraph workflow with a durable SQLite checkpoint and explicit interrupt."""

from __future__ import annotations

import asyncio
import uuid
from contextlib import contextmanager
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app import core


class AgentState(TypedDict, total=False):
    session_id: str
    device_id: str
    query: str
    normalized_query: str
    retrieved_evidence: list[dict[str, Any]]
    graph_results: list[dict[str, Any]]
    scada_data: list[dict[str, Any]]
    reasoning: dict[str, Any]
    confidence: float
    safety_passed: bool
    current_node: str
    human_review_status: str
    approval: dict[str, Any]
    steps: int
    tool_calls: int
    output: dict[str, Any]


def advance(state, node, **updates):
    steps = state.get("steps", 0) + 1
    if steps > 20 or updates.get("tool_calls", state.get("tool_calls", 0)) > 15:
        raise RuntimeError("工作流预算超限，停止执行并要求人工接管")
    return {"steps": steps, "current_node": node, **updates}


def input_node(state):
    return advance(
        state, "input", session_id=state.get("session_id") or uuid.uuid4().hex, human_review_status="PENDING"
    )


def normalize_node(state):
    rewritten = core.rewrite_query(state["query"])
    return advance(state, "normalize", normalized_query=rewritten["normalized_query"])


def retrieve_node(state):
    result = asyncio.run(core.search(state["query"]))
    return advance(
        state,
        "retrieve",
        retrieved_evidence=result.get("results", []),
        graph_results=result.get("graph_matches", []),
        tool_calls=state.get("tool_calls", 0) + 2,
    )


def scada_node(state):
    return advance(
        state,
        "scada",
        scada_data=[core.scada_snapshot(xid) for xid in core.MOCK_POINTS],
        tool_calls=state.get("tool_calls", 0) + 1,
    )


def evidence_node(state):
    return advance(state, "evidence_fusion")


def reasoning_node(state):
    diagnosis = asyncio.run(core.diagnose(state["query"], state.get("device_id")))
    return advance(state, "reasoning", reasoning=diagnosis, confidence=diagnosis["confidence_score"])


def safety_node(state):
    steps = state.get("reasoning", {}).get("repair_steps_with_safety", [])
    passed = bool(
        steps
        and steps[0].get("is_safety_warning")
        and all(t in steps[0].get("action", "") for t in ("停电", "挂牌", "验电", "放电", "接地"))
    )
    return advance(state, "safety", safety_passed=passed)


def confidence_node(state):
    return advance(
        state,
        "confidence",
        human_review_status="REQUIRED"
        if state.get("confidence", 0) < 0.75 or not state.get("safety_passed")
        else "PENDING_SUPERVISOR",
    )


def human_node(state):
    # interrupt persists the entire state before any user review can resume execution.
    decision = interrupt(
        {
            "reason": state.get("human_review_status"),
            "confidence": state.get("confidence"),
            "requires_role": "maintenance_supervisor",
            "data_status": "MOCK",
            "diagnosis": state.get("reasoning"),
        }
    )
    if decision.get("role") != "maintenance_supervisor":
        raise PermissionError("维修主管才能恢复审批节点")
    reviewed = {
        "reviewer": decision.get("actor"),
        "role": decision.get("role"),
        "decision": decision.get("decision"),
        "reviewed_at": core.utc_now(),
        "note": decision.get("note", ""),
    }
    return advance(state, "human_review", human_review_status="REVIEWED", approval=reviewed)


def output_node(state):
    return advance(
        state,
        "output",
        output={
            **state.get("reasoning", {}),
            "human_review": state.get("approval"),
            "workflow_steps": state.get("steps", 0) + 1,
            "session_id": state["session_id"],
        },
    )


@contextmanager
def compiled_graph():
    core.RUNTIME.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(core.RUNTIME / "checkpoints.sqlite")) as checkpointer:
        workflow = StateGraph(AgentState)
        nodes = [
            ("input", input_node),
            ("normalize", normalize_node),
            ("retrieve", retrieve_node),
            ("scada", scada_node),
            ("evidence_fusion", evidence_node),
            ("reasoning", reasoning_node),
            ("safety", safety_node),
            ("confidence", confidence_node),
            ("human_review", human_node),
            ("output", output_node),
        ]
        for name, fn in nodes:
            workflow.add_node(name + "_node", fn)
        workflow.add_edge(START, "input_node")
        for (left, _), (right, _) in zip(nodes, nodes[1:]):
            workflow.add_edge(left + "_node", right + "_node")
        workflow.add_edge("output_node", END)
        yield workflow.compile(checkpointer=checkpointer)


def start(query, device_id=None, session_id=None):
    session_id = session_id or uuid.uuid4().hex
    with compiled_graph() as graph:
        output = graph.invoke(
            {"session_id": session_id, "query": query, "device_id": device_id, "steps": 0, "tool_calls": 0},
            config={"configurable": {"thread_id": session_id}, "recursion_limit": 20},
        )
        return {
            "session_id": session_id,
            "pending": bool(output.get("__interrupt__")),
            "state": {k: v for k, v in output.items() if k != "__interrupt__"},
        }


def resume(session_id, actor, role, decision, note=""):
    if role != "maintenance_supervisor":
        raise PermissionError("维修主管才能恢复审批节点")
    if decision not in {"approve", "reject"}:
        raise ValueError("decision必须为approve/reject")
    with compiled_graph() as graph:
        output = graph.invoke(
            Command(resume={"actor": actor, "role": role, "decision": decision, "note": note}),
            config={"configurable": {"thread_id": session_id}, "recursion_limit": 20},
        )
        return {
            "session_id": session_id,
            "pending": bool(output.get("__interrupt__")),
            "state": {k: v for k, v in output.items() if k != "__interrupt__"},
        }
