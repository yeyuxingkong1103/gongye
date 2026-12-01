# -*- coding: utf-8 -*-
"""多 Agent 运行器（与单体共用 Trace/上下文/中断恢复语义）。"""
from __future__ import annotations

from typing import Dict, Optional

from langgraph.types import Command

from ..agent.context import reset_agent_context, set_agent_context
from ..agent.runner import _public_state, _serialize_interrupts
from ..agent.state import new_state
from ..common.tracing import new_trace, reset_current_trace, set_current_trace
from ..common.utils import now_iso
from .graph_multi import build_multi_graph


def get_multi_app(runtime, mode: str, prompt_mode: str, checkpointer_kind: str = "memory"):
    if not hasattr(runtime, "_multi_apps"):
        runtime._multi_apps = {}
    key = f"{mode}:{prompt_mode}:{checkpointer_kind}"
    if key not in runtime._multi_apps:
        cp = getattr(runtime, "async_checkpointer", None) if checkpointer_kind == "sqlite" else None
        runtime._multi_apps[key] = build_multi_graph(runtime, mode=mode, prompt_mode=prompt_mode,
                                                     checkpointer_kind=checkpointer_kind,
                                                     checkpointer=cp)
    return runtime._multi_apps[key]


def _cfg(runtime, session_id, mode, prompt_mode):
    return {"configurable": {"thread_id": session_id, "mode": mode,
                             "prompt_mode": prompt_mode, "runtime": runtime}}


async def run_multi(runtime, query: str, session_id: str = "", device_id: str = "",
                    user_role: str = "technician", mode: str = "interactive",
                    prompt_mode: str = "none", checkpointer_kind: str = "memory") -> Dict:
    session_id = session_id or f"S-MULTI-{now_iso().replace(':', '').replace('-', '')[:14]}"
    app = get_multi_app(runtime, mode, prompt_mode, checkpointer_kind)
    cfg = _cfg(runtime, session_id, mode, prompt_mode)
    recorder = new_trace(name=f"multi:{session_id}")
    token = set_current_trace(recorder)
    context_token = set_agent_context(runtime, {"mode": mode, "prompt_mode": prompt_mode})
    state = new_state(session_id=session_id, thread_id=session_id, device_id=device_id,
                      user_role=user_role, raw_query=query, trace_id=recorder.trace_id,
                      max_steps=runtime.config.get("max_steps", 20),
                      max_tool_calls=runtime.config.get("max_tool_calls", 15))
    try:
        result = await app.ainvoke(state, cfg)
        values = dict((await app.aget_state(cfg)).values)
        interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
        if interrupts:
            return {"status": "WAITING_REVIEW", "session_id": session_id,
                    "trace_id": recorder.trace_id, "interrupt": _serialize_interrupts(interrupts),
                    "state": _public_state(values), "architecture": "multi-agent"}
        return {"status": values.get("final_status", "COMPLETED"), "session_id": session_id,
                "trace_id": recorder.trace_id, "output": values.get("output", {}),
                "state": _public_state(values), "full_state": values,
                "architecture": "multi-agent", "summary": recorder.summarize()}
    finally:
        reset_agent_context(context_token)
        reset_current_trace(token)


async def resume_multi(runtime, session_id: str, decision: Dict, mode: str = "interactive",
                       prompt_mode: str = "none", checkpointer_kind: str = "memory") -> Dict:
    app = get_multi_app(runtime, mode, prompt_mode, checkpointer_kind)
    cfg = _cfg(runtime, session_id, mode, prompt_mode)
    recorder = new_trace(name=f"multi-resume:{session_id}")
    token = set_current_trace(recorder)
    context_token = set_agent_context(runtime, {"mode": mode, "prompt_mode": prompt_mode})
    try:
        await app.ainvoke(Command(resume=decision), cfg)
        values = dict((await app.aget_state(cfg)).values)
        return {"status": values.get("final_status", "COMPLETED"), "session_id": session_id,
                "trace_id": recorder.trace_id, "output": values.get("output", {}),
                "state": _public_state(values), "full_state": values,
                "architecture": "multi-agent", "summary": recorder.summarize()}
    finally:
        reset_agent_context(context_token)
        reset_current_trace(token)
