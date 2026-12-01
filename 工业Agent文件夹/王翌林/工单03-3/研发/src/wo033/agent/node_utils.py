# -*- coding: utf-8 -*-
"""节点包装：步数/工具预算、异常重试、Trace span、状态增量合并。"""
from __future__ import annotations

import time
from typing import Callable, Dict

from langchain_core.runnables import RunnableConfig

from ..common.utils import now_iso
from ..common.tracing import get_current_trace
from .context import get_agent_options, get_agent_runtime, node_config
from .state import DiagnosisState

try:  # 中断异常必须向上抛给 LangGraph，不能被节点重试吞掉
    from langgraph.errors import GraphInterrupt
except Exception:  # pragma: no cover
    GraphInterrupt = ()  # type: ignore


def get_runtime(config: Dict):
    return (config or {}).get("configurable", {}).get("runtime")


def get_trace(runtime):
    return get_current_trace() or getattr(runtime, "trace", None)


BUDGET_EXEMPT = {"review_decision", "human_review", "output", "multi_output",
                 "rejected", "cached_output"}


def traced_node(name: str, fn: Callable, tool_cost_default: int = 0) -> Callable:
    """包装同步节点；返回增量 State。"""

    def wrapper(state: DiagnosisState, config: RunnableConfig = None) -> Dict:
        runtime = (config or {}).get("configurable", {}).get("runtime") or get_agent_runtime()
        options = (config or {}).get("configurable") or get_agent_options()
        if config is None:
            config = node_config(runtime, options)
        mode = options.get("mode", "interactive")
        max_steps = int(state.get("max_steps", 20))
        max_tools = int(state.get("max_tool_calls", 15))
        steps = int(state.get("steps", 0))
        if (state.get("budget_exceeded") or steps + 1 > max_steps) and name not in BUDGET_EXEMPT:
            return {"current_node": name, "budget_exceeded": True,
                    "node_history": [{"node": name, "at": now_iso(), "skipped": True,
                                      "reason": "step_budget_exceeded"}]}
        span = None
        recorder = get_trace(runtime)
        if recorder is not None:
            span_ctx = recorder.span(name=name, node=name,
                                     attributes={"mode": mode,
                                                 "device_id": state.get("device_id", "")})
            span = span_ctx.__enter__()
        started = time.perf_counter()
        attempts = 0
        last_error = None
        result: Dict = {}
        retry_cfg = (runtime.config.get("node_retry", {}) if runtime else {}) or {}
        max_attempts = int(retry_cfg.get("attempts", 2))
        backoff = int(retry_cfg.get("backoff_ms", 150)) / 1000
        while attempts < max_attempts:
            attempts += 1
            try:
                result = fn(state, config) or {}
                last_error = None
                break
            except Exception as exc:  # 节点级异常治理
                if GraphInterrupt and isinstance(exc, GraphInterrupt):
                    if span is not None:
                        span["status"] = "INTERRUPTED"
                        span_ctx.__exit__(None, None, None)
                    raise
                last_error = {"node": name, "error": f"{type(exc).__name__}: {exc}",
                              "attempt": attempts, "at": now_iso()}
                if attempts < max_attempts:
                    time.sleep(backoff * attempts)
        duration = round((time.perf_counter() - started) * 1000, 2)
        tokens_in = int(result.pop("_tokens_in", 0))
        tokens_out = int(result.pop("_tokens_out", 0))
        extra_steps = int(result.pop("_extra_steps", 0))
        tool_cost = int(result.pop("_tool_calls", tool_cost_default))
        tool_calls = int(state.get("tool_calls", 0)) + tool_cost
        error_rows = [last_error] if last_error else []
        out = {
            **result, "current_node": name,
            "steps": steps + 1 + extra_steps, "tool_calls": tool_calls,
            "node_history": [{"node": name, "at": now_iso(), "duration_ms": duration,
                              "attempts": attempts, "tool_calls": tool_cost,
                              "status": "ERROR" if last_error else "OK"}],
            "errors": error_rows,
        }
        if tool_calls > max_tools:
            out["budget_exceeded"] = True
            out["errors"] = error_rows + [{"node": name, "error": "tool_budget_exceeded",
                                           "tool_calls": tool_calls, "at": now_iso()}]
        if span is not None:
            if recorder is not None:
                recorder.add_tokens(span, tokens_in, tokens_out)
            span["attributes"].update({"attempts": attempts, "tool_calls": tool_cost,
                                       "duration_ms": duration,
                                       "status": "ERROR" if last_error else "OK"})
            span["evidence_summary"] = str(result.get("evidence_summary", ""))[:180]
            span_ctx.__exit__(*((Exception, Exception(last_error["error"]), None)
                                if last_error else (None, None, None)))
        return out

    return wrapper


def traced_async_node(name: str, fn: Callable, tool_cost_default: int = 0) -> Callable:
    """包装异步节点（SCADA / 记忆检索并行 I/O）。"""

    async def wrapper(state: DiagnosisState, config: RunnableConfig = None) -> Dict:
        runtime = (config or {}).get("configurable", {}).get("runtime") or get_agent_runtime()
        recorder = get_trace(runtime)
        options = (config or {}).get("configurable") or get_agent_options()
        if config is None:
            config = node_config(runtime, options)
        mode = options.get("mode", "interactive")
        max_steps = int(state.get("max_steps", 20))
        max_tools = int(state.get("max_tool_calls", 15))
        steps = int(state.get("steps", 0))
        if (state.get("budget_exceeded") or steps + 1 > max_steps) and name not in BUDGET_EXEMPT:
            return {"current_node": name, "budget_exceeded": True,
                    "node_history": [{"node": name, "at": now_iso(), "skipped": True,
                                      "reason": "step_budget_exceeded"}]}
        span_ctx = get_trace(runtime).span(name=name, node=name,
                                           attributes={"mode": mode,
                                                       "device_id": state.get("device_id", "")})
        span = span_ctx.__enter__()
        started = time.perf_counter()
        attempts = 0
        last_error = None
        result: Dict = {}
        retry_cfg = (runtime.config.get("node_retry", {}) if runtime else {}) or {}
        max_attempts = int(retry_cfg.get("attempts", 2))
        backoff = int(retry_cfg.get("backoff_ms", 150)) / 1000
        while attempts < max_attempts:
            attempts += 1
            try:
                result = await fn(state, config) or {}
                last_error = None
                break
            except Exception as exc:
                if GraphInterrupt and isinstance(exc, GraphInterrupt):
                    if span is not None:
                        span["status"] = "INTERRUPTED"
                        span_ctx.__exit__(None, None, None)
                    raise
                last_error = {"node": name, "error": f"{type(exc).__name__}: {exc}",
                              "attempt": attempts, "at": now_iso()}
                if attempts < max_attempts:
                    import asyncio
                    await asyncio.sleep(backoff * attempts)
        duration = round((time.perf_counter() - started) * 1000, 2)
        tokens_in = int(result.pop("_tokens_in", 0))
        tokens_out = int(result.pop("_tokens_out", 0))
        extra_steps = int(result.pop("_extra_steps", 0))
        tool_cost = int(result.pop("_tool_calls", tool_cost_default))
        tool_calls = int(state.get("tool_calls", 0)) + tool_cost
        error_rows = [last_error] if last_error else []
        out = {
            **result, "current_node": name,
            "steps": steps + 1 + extra_steps, "tool_calls": tool_calls,
            "node_history": [{"node": name, "at": now_iso(), "duration_ms": duration,
                              "attempts": attempts, "tool_calls": tool_cost,
                              "status": "ERROR" if last_error else "OK"}],
            "errors": error_rows,
        }
        if tool_calls > max_tools:
            out["budget_exceeded"] = True
        if span is not None:
            if recorder is not None:
                recorder.add_tokens(span, tokens_in, tokens_out)
            span["attributes"].update({"attempts": attempts, "tool_calls": tool_cost,
                                       "duration_ms": duration})
            span["evidence_summary"] = str(result.get("evidence_summary", ""))[:180]
            span_ctx.__exit__(*((Exception, Exception(last_error["error"]), None)
                                if last_error else (None, None, None)))
        return out

    return wrapper
