# -*- coding: utf-8 -*-
"""Supervisor 多 Agent LangGraph：诊断 → 备件 → 派工 → 仲裁 → 审核 → 输出。"""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from ..agent.checkpoint import build_checkpointer
from ..agent.node_utils import traced_async_node, traced_node
from ..agent.nodes_reasoning import human_review_node, rejected_node, review_decision_node
from ..agent.runtime import AgentRuntime
from ..agent.state import DiagnosisState
from .agents import (diagnosis_agent, dispatch_agent, multi_output, spare_agent,
                     supervisor_arbitrate, supervisor_plan)


def _after_review(state: DiagnosisState) -> str:
    return "human_review" if state.get("review_required") else "multi_output"


def _after_human(state: DiagnosisState) -> str:
    return "multi_output" if (state.get("review") or {}).get("approved") else "rejected"


def build_multi_graph(runtime: AgentRuntime, mode: str = "interactive",
                      prompt_mode: str = "none", checkpointer_kind: str = "memory",
                      checkpointer=None):
    graph = StateGraph(DiagnosisState)
    graph.add_node("supervisor_plan", traced_node("supervisor_plan", supervisor_plan))
    graph.add_node("diagnosis_agent", traced_async_node("diagnosis_agent", diagnosis_agent))
    graph.add_node("spare_agent", traced_node("spare_agent", spare_agent))
    graph.add_node("dispatch_agent", traced_node("dispatch_agent", dispatch_agent))
    graph.add_node("supervisor_arbitrate", traced_node("supervisor_arbitrate", supervisor_arbitrate))
    graph.add_node("review_decision", traced_node("review_decision", review_decision_node))
    graph.add_node("human_review", traced_async_node("human_review", human_review_node))
    graph.add_node("multi_output", traced_node("multi_output", multi_output))
    graph.add_node("rejected", traced_node("rejected", rejected_node))

    graph.add_edge(START, "supervisor_plan")
    graph.add_edge("supervisor_plan", "diagnosis_agent")
    graph.add_edge("diagnosis_agent", "spare_agent")
    graph.add_edge("spare_agent", "dispatch_agent")
    graph.add_edge("dispatch_agent", "supervisor_arbitrate")
    graph.add_edge("supervisor_arbitrate", "review_decision")
    graph.add_conditional_edges("review_decision", _after_review,
                                {"human_review": "human_review", "multi_output": "multi_output"})
    graph.add_conditional_edges("human_review", _after_human,
                                {"multi_output": "multi_output", "rejected": "rejected"})
    graph.add_edge("multi_output", END)
    graph.add_edge("rejected", END)
    if checkpointer is None:
        checkpointer, meta = build_checkpointer(checkpointer_kind)
        runtime.checkpoint_meta = meta
    app = graph.compile(checkpointer=checkpointer)
    app.wo033_meta = {
        "graph": "multi", "mode": mode, "prompt_mode": prompt_mode,
        "checkpointer": getattr(runtime, "checkpoint_meta", {"backend": "injected"}),
        "nodes": ["supervisor_plan", "diagnosis_agent", "spare_agent", "dispatch_agent",
                  "supervisor_arbitrate", "review_decision", "human_review", "multi_output"],
        "config_version": runtime.config["config_version"],
        "max_handoffs": runtime.config.get("max_handoffs", 8),
    }
    return app
