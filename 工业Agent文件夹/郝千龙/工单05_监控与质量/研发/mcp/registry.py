# -*- coding: utf-8 -*-
"""MCP 工具注册表（工单 03-4 / R4：MCP Server ≥3 工具 + 动态发现）。

设计要点
--------
1. 工具用装饰器注册，``tools/list`` 动态返回，不在代码里写死清单；
2. 每个工具声明 JSON Schema，调用前做必填校验，错误以 JSON-RPC 错误返回；
3. 注册表与传输层解耦：stdio MCP Server、HTTP 适配器、单元测试共用同一实现。

MCP 协议版本：2024-11-05（JSON-RPC 2.0）。
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List


@dataclass
class ToolSpec:
    """一个可被 MCP 客户端发现的工具。"""

    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Awaitable[Any]]

    def descriptor(self) -> Dict[str, Any]:
        """转换为 MCP ``tools/list`` 的标准结构。"""
        return {"name": self.name, "description": self.description,
                "inputSchema": self.input_schema}


class ToolRegistry:
    """工具注册与调用（线程内单例即可，无全局状态）。"""

    def __init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}

    # ------------------------------------------------------------------
    def register(self, name: str, description: str,
                 input_schema: Dict[str, Any]):
        """装饰器：把 async 方法注册为 MCP 工具。"""
        def decorator(func):
            self._tools[name] = ToolSpec(name=name, description=description,
                                         input_schema=input_schema, handler=func)
            return func
        return decorator

    def add(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def list_tools(self) -> List[Dict[str, Any]]:
        """按名称排序返回，保证 tools/list 输出稳定可 diff。"""
        return [self._tools[k].descriptor() for k in sorted(self._tools)]

    def names(self) -> List[str]:
        return sorted(self._tools)

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    # ------------------------------------------------------------------
    @staticmethod
    def _check_required(spec: ToolSpec, arguments: Dict[str, Any]) -> List[str]:
        """校验 JSON Schema 的 required 字段，返回缺失列表。"""
        required = (spec.input_schema or {}).get("required", [])
        return [key for key in required if arguments.get(key) in (None, "", [], {})]

    async def call(self, name: str, arguments: Dict[str, Any] | None) -> Any:
        """调用工具；未知工具/缺参抛 ValueError，由传输层转 JSON-RPC 错误。"""
        spec = self.get(name)
        if spec is None:
            raise ValueError(f"未知工具: {name}")
        arguments = arguments or {}
        missing = self._check_required(spec, arguments)
        if missing:
            raise ValueError(f"缺少必填参数: {', '.join(missing)}")
        result = spec.handler(arguments)
        if inspect.isawaitable(result):
            result = await result
        return result
