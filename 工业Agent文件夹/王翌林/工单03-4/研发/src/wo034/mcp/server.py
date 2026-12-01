# -*- coding: utf-8 -*-
"""MCP Server：JSON-RPC 2.0 协议实现（initialize / tools/list / tools/call）。"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from ..common.rbac import Actor
from .registry import MCPRegistry

PROTOCOL_VERSION = "2024-11-05"


class MCPServer:
    """把注册中心包装成 MCP Server，可挂到 HTTP 或 stdio。"""

    def __init__(self, registry: MCPRegistry, name: str = "wo034-industrial-mcp",
                 version: str = "1.0.0") -> None:
        self.registry = registry
        self.name = name
        self.version = version

    def _result(self, req_id: Any, result: Dict) -> Dict:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _error(self, req_id: Any, code: int, message: str,
               data: Optional[Dict] = None) -> Dict:
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": code, "message": message, "data": data or {}}}

    async def handle(self, request: Dict) -> Dict:
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params") or {}
        if method == "initialize":
            return self._result(req_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
            })
        if method == "ping":
            return self._result(req_id, {})
        if method == "tools/list":
            return self._result(req_id, {"tools": self.registry.list_tools()})
        if method == "tools/call":
            name = params.get("name")
            if not name:
                return self._error(req_id, -32602, "Missing tool name")
            actor_data = params.get("actor") or {}
            actor = Actor(**{k: v for k, v in actor_data.items()
                             if k in ("user_id", "name", "role", "site",
                                      "certificates", "all_sites")})
            outcome = await self.registry.call(
                name, params.get("arguments") or {}, actor,
                approval_token=params.get("approval_token", ""),
                discovered_by=params.get("discovered_by", "mcp.tools/call"))
            text = json.dumps(outcome, ensure_ascii=False, default=str)
            return self._result(req_id, {
                "content": [{"type": "text", "text": text}],
                "isError": not outcome.get("ok", False),
                "structuredContent": outcome,
            })
        return self._error(req_id, -32601, f"Method not found: {method}")

    async def handle_line(self, line: str) -> str:
        try:
            request = json.loads(line)
        except Exception:
            return json.dumps(self._error(None, -32700, "Parse error"), ensure_ascii=False)
        response = await self.handle(request)
        return json.dumps(response, ensure_ascii=False, default=str)
