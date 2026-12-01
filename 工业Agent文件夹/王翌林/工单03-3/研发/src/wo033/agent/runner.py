# -*- coding: utf-8 -*-
"""Agent 运行器：构建/复用编译图、Trace 上下文、中断与恢复。"""
from __future__ import annotations

from typing import Dict, Optional

from langgraph.types import Command

from ..common.tracing import new_trace, reset_current_trace, set_current_trace
from ..common.utils import now_iso
from .context import reset_agent_context, set_agent_context
from .graph_single import build_single_graph
from .runtime import AgentRuntime
from .state import new_state


class DiagnosisRunner:
    """诊断会话应用服务：复用编译图，绑定Trace与上下文，并管理人工审核恢复。

    上下文必须在finally中释放，避免并发会话串用runtime；输出仅暴露允许的状态字段。
    """

    @staticmethod
    def _app_key(mode: str, prompt_mode: str, cp_kind: str, graph: str = "single") -> str:
        return f"{graph}:{mode}:{prompt_mode}:{cp_kind}"


    @staticmethod
    def get_app(runtime: AgentRuntime, mode: str, prompt_mode: str,
                checkpointer_kind: str = "memory", scenario: Optional[str] = None):
        if not hasattr(runtime, "_apps"):
            runtime._apps = {}
        key = DiagnosisRunner._app_key(mode, prompt_mode, checkpointer_kind)
        if key not in runtime._apps:
            cp = getattr(runtime, "async_checkpointer", None) if checkpointer_kind == "sqlite" else None
            runtime._apps[key] = build_single_graph(runtime, mode=mode, prompt_mode=prompt_mode,
                                                    checkpointer_kind=checkpointer_kind,
                                                    checkpointer=cp, scenario=scenario)
        return runtime._apps[key]


    @staticmethod
    def make_config(runtime: AgentRuntime, session_id: str, mode: str,
                    prompt_mode: str, scenario: Optional[str] = None) -> Dict:
        return {"configurable": {"thread_id": session_id, "mode": mode,
                                 "prompt_mode": prompt_mode, "scenario": scenario,
                                 "runtime": runtime}}


    @staticmethod
    async def run_diagnosis(runtime: AgentRuntime, query: str, session_id: str = "",
                            device_id: str = "", user_role: str = "technician",
                            mode: str = "interactive", prompt_mode: str = "none",
                            checkpointer_kind: str = "memory", scenario: Optional[str] = None,
                            ocr_text: str = "", max_steps: Optional[int] = None,
                            max_tool_calls: Optional[int] = None,
                            trace_id: str = "", query_metadata: Optional[Dict] = None) -> Dict:
        session_id = session_id or f"S-{now_iso().replace(':', '').replace('-', '')[:15]}"
        app = DiagnosisRunner.get_app(runtime, mode, prompt_mode, checkpointer_kind, scenario)
        cfg = DiagnosisRunner.make_config(runtime, session_id, mode, prompt_mode, scenario)
        recorder = new_trace(name=f"diagnosis:{session_id}")
        if trace_id:
            recorder.trace_id = trace_id
        token = set_current_trace(recorder)
        context_token = set_agent_context(runtime, {"mode": mode, "prompt_mode": prompt_mode,
                                                   "scenario": scenario})
        state = new_state(session_id=session_id, thread_id=session_id, device_id=device_id,
                          user_role=user_role, raw_query=query, ocr_text=ocr_text,
                          query_metadata=query_metadata or {},
                          trace_id=recorder.trace_id,
                          max_steps=min(int(max_steps or runtime.config.get("max_steps", 20)), 20),
                          max_tool_calls=min(int(max_tool_calls or runtime.config.get("max_tool_calls", 15)), 15))
        try:
            result = await app.ainvoke(state, cfg)
            snapshot = await app.aget_state(cfg)
            values = dict(snapshot.values)
            interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
            if interrupts:
                return {"status": "WAITING_REVIEW", "session_id": session_id,
                        "trace_id": recorder.trace_id, "interrupt": DiagnosisRunner._serialize_interrupts(interrupts),
                        "state": DiagnosisRunner._public_state(values), "checkpoint": app.wo033_meta.get("checkpointer")}
            return {"status": values.get("final_status", "COMPLETED"), "session_id": session_id,
                    "trace_id": recorder.trace_id, "output": values.get("output", {}),
                    "state": DiagnosisRunner._public_state(values), "full_state": values,
                    "checkpoint": app.wo033_meta.get("checkpointer"),
                    "summary": recorder.summarize()}
        finally:
            reset_agent_context(context_token)
            reset_current_trace(token)


    @staticmethod
    async def resume_diagnosis(runtime: AgentRuntime, session_id: str, decision: Dict,
                               mode: str = "interactive", prompt_mode: str = "none",
                               checkpointer_kind: str = "memory",
                               scenario: Optional[str] = None) -> Dict:
        app = DiagnosisRunner.get_app(runtime, mode, prompt_mode, checkpointer_kind, scenario)
        cfg = DiagnosisRunner.make_config(runtime, session_id, mode, prompt_mode, scenario)
        recorder = new_trace(name=f"resume:{session_id}")
        token = set_current_trace(recorder)
        context_token = set_agent_context(runtime, {"mode": mode, "prompt_mode": prompt_mode,
                                                     "scenario": scenario})
        try:
            result = await app.ainvoke(Command(resume=decision), cfg)
            snapshot = await app.aget_state(cfg)
            values = dict(snapshot.values)
            return {"status": values.get("final_status", "COMPLETED"), "session_id": session_id,
                    "trace_id": recorder.trace_id, "output": values.get("output", {}),
                    "state": DiagnosisRunner._public_state(values), "full_state": values,
                    "summary": recorder.summarize()}
        finally:
            reset_agent_context(context_token)
            reset_current_trace(token)


    @staticmethod
    def _serialize_interrupts(interrupts) -> list:
        rows = []
        for item in interrupts or []:
            rows.append({"value": getattr(item, "value", None), "id": getattr(item, "id", "")})
        return rows


    @staticmethod
    def _public_state(state: Dict) -> Dict:
        keys = ("session_id", "device_id", "steps", "tool_calls", "budget_exceeded",
                "current_node", "review_required", "review", "confidence", "safety",
                "final_status", "node_history", "handoff_count", "handoffs", "errors")
        return {k: state.get(k) for k in keys}


_app_key = DiagnosisRunner._app_key
get_app = DiagnosisRunner.get_app
make_config = DiagnosisRunner.make_config
run_diagnosis = DiagnosisRunner.run_diagnosis
resume_diagnosis = DiagnosisRunner.resume_diagnosis
_serialize_interrupts = DiagnosisRunner._serialize_interrupts
_public_state = DiagnosisRunner._public_state
