# -*- coding: utf-8 -*-
"""单体诊断 LangGraph：StateGraph + 条件分支 + LOTO 重生成 + 人工审核中断。"""
from __future__ import annotations

from typing import Dict, Optional

from langgraph.graph import END, START, StateGraph

from .checkpoint import build_checkpointer
from .node_utils import traced_async_node, traced_node
from .nodes_core import (cache_lookup, cached_output_node, fuse_node, input_guard,
                         intent_node, memory_recall, rag_node, scada_node)
from .nodes_reasoning import (confidence_node, human_review_node, output_node,
                              reason_node, rejected_node, review_decision_node,
                              safety_check_node, safety_regen_node)
from .runtime import AgentRuntime
from .state import DiagnosisState


def _after_cache(state: DiagnosisState) -> str:
    return "cached_output" if state.get("cache_hit") else "memory_recall"


def _after_safety(state: DiagnosisState, max_regen: int) -> str:
    # 预算耗尽时安全节点已被跳过，必须直接进入置信度/审核分支，避免
    # safety_check ⇄ safety_regen 空转导致 GraphRecursionError。
    if state.get("budget_exceeded"):
        return "confidence"
    safety = state.get("safety") or {}
    if safety.get("compliant"):
        return "confidence"
    if int(state.get("regen_count", 0)) < max_regen:
        return "safety_regen"
    return "confidence"


def _after_review_decision(state: DiagnosisState) -> str:
    return "human_review" if state.get("review_required") else "output"


def _after_human_review(state: DiagnosisState) -> str:
    review = state.get("review") or {}
    return "output" if review.get("approved") else "rejected"


def build_single_graph(runtime: AgentRuntime, mode: str = "interactive",
                       prompt_mode: str = "none", checkpointer_kind: str = "memory",
                       checkpointer=None, scenario: Optional[str] = None):
    """构建并编译单体 Agent。mode=eval 时人工审核节点自动放行（仍保留 review_required 标记）。"""
    max_regen = int(runtime.config.get("max_regenerate", 1))
    graph = StateGraph(DiagnosisState)
    graph.add_node("input_guard", traced_node("input_guard", input_guard))
    graph.add_node("intent", traced_node("intent", intent_node))
    graph.add_node("cache_lookup", traced_node("cache_lookup", cache_lookup))
    graph.add_node("cached_output", traced_node("cached_output", cached_output_node))
    graph.add_node("memory_recall", traced_async_node("memory_recall", memory_recall))
    graph.add_node("rag", traced_async_node("rag", rag_node))
    graph.add_node("scada", traced_async_node("scada", scada_node))
    graph.add_node("fuse", traced_node("fuse", fuse_node))
    graph.add_node("reason", traced_node("reason", reason_node))
    graph.add_node("safety_check", traced_node("safety_check", safety_check_node))
    graph.add_node("safety_regen", traced_node("safety_regen", safety_regen_node))
    graph.add_node("confidence", traced_node("confidence", confidence_node))
    graph.add_node("review_decision", traced_node("review_decision", review_decision_node))
    graph.add_node("human_review", traced_async_node("human_review", human_review_node))
    graph.add_node("output", traced_node("output", output_node))
    graph.add_node("rejected", traced_node("rejected", rejected_node))

    graph.add_edge(START, "input_guard")
    graph.add_edge("input_guard", "intent")
    graph.add_edge("intent", "cache_lookup")
    graph.add_conditional_edges("cache_lookup", _after_cache,
                                {"cached_output": "cached_output",
                                 "memory_recall": "memory_recall"})
    graph.add_edge("cached_output", END)
    graph.add_edge("memory_recall", "rag")
    graph.add_edge("rag", "scada")
    graph.add_edge("scada", "fuse")
    graph.add_edge("fuse", "reason")
    graph.add_edge("reason", "safety_check")
    graph.add_conditional_edges("safety_check",
                                lambda s: _after_safety(s, max_regen),
                                {"confidence": "confidence",
                                 "safety_regen": "safety_regen",
                                 "review_decision": "review_decision"})
    graph.add_edge("safety_regen", "safety_check")
    graph.add_edge("confidence", "review_decision")
    graph.add_conditional_edges("review_decision", _after_review_decision,
                                {"human_review": "human_review", "output": "output"})
    graph.add_conditional_edges("human_review", _after_human_review,
                                {"output": "output", "rejected": "rejected"})
    graph.add_edge("output", END)
    graph.add_edge("rejected", END)

    if checkpointer is None:
        checkpointer, cp_meta = build_checkpointer(checkpointer_kind)
        runtime.checkpoint_meta = cp_meta
    app = graph.compile(checkpointer=checkpointer)
    app.wo033_meta = {
        "graph": "single", "mode": mode, "prompt_mode": prompt_mode,
        "checkpointer": getattr(runtime, "checkpoint_meta", {"backend": "injected"}),
        "nodes": ["input_guard", "intent", "cache_lookup", "memory_recall", "rag", "scada",
                  "fuse", "reason", "safety_check", "safety_regen", "confidence",
                  "review_decision", "human_review", "output"],
        "config_version": runtime.config["config_version"],
        "max_steps": runtime.config.get("max_steps", 20),
        "max_tool_calls": runtime.config.get("max_tool_calls", 15),
    }
    return app
