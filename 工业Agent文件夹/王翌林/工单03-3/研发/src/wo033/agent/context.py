# -*- coding: utf-8 -*-
"""运行上下文：向 LangGraph 节点注入 runtime 与本次运行选项（并发安全）。"""
from __future__ import annotations

import contextvars
from typing import Dict, Optional

_RUNTIME = contextvars.ContextVar("wo033_runtime", default=None)
_OPTIONS = contextvars.ContextVar("wo033_options", default=None)


def set_agent_context(runtime, options: Dict):
    return (_RUNTIME.set(runtime), _OPTIONS.set(options))


def reset_agent_context(tokens) -> None:
    runtime_token, options_token = tokens
    _RUNTIME.reset(runtime_token)
    _OPTIONS.reset(options_token)


def get_agent_runtime():
    return _RUNTIME.get()


def get_agent_options() -> Dict:
    return _OPTIONS.get() or {}


def node_config(runtime=None, options: Optional[Dict] = None) -> Dict:
    runtime = runtime or get_agent_runtime()
    return {"configurable": {**(options or get_agent_options()), "runtime": runtime}}
