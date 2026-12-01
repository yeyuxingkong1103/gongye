# -*- coding: utf-8 -*-
"""MCP Server（stdio / JSON-RPC 2.0），工单 03-4 工程化交付。

为什么自己实现协议层
--------------------
本机为离线交付环境，不引入额外 MCP SDK 依赖；协议只依赖 stdin/stdout 的
一行一个 JSON-RPC 消息，客户端（Claude Desktop / Cursor / 自研 Agent）可直接
用标准 MCP 配置接入：

    {"mcpServers": {"industrial-agent": {
        "command": "python", "args": ["-m", "src.mcp.server"]}}}

支持方法：initialize / notifications/initialized / ping / tools/list / tools/call。
工具清单由 ``ToolRegistry`` 动态生成，新增工具无需改协议层。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any, Callable, Dict, Optional

from src.mcp.registry import ToolRegistry
from src.mcp.toolbox import ToolBox, build_registry

PROTOCOL_VERSION = "2024-11-05"


class McpServer:
    """JSON-RPC 2.0 服务端：只做协议解析与错误映射，业务在工具注册表。"""

    def __init__(self, registry: ToolRegistry | None = None,
                 name: str = "industrial-fault-agent", version: str = "1.0.0") -> None:
        self.registry = registry or build_registry(ToolBox())
        self.name = name
        self.version = version

    # ------------------------------------------------------------------
    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": code, "message": message}}

    @staticmethod
    def _ok(req_id: Any, result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    # ------------------------------------------------------------------
    async def handle(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """处理单条请求；通知（无 id）返回 None，不写响应。"""
        if request.get("jsonrpc") != "2.0" or "method" not in request:
            return self._error(request.get("id"), -32600, "Invalid Request")
        method = request["method"]
        params = request.get("params") or {}
        req_id = request.get("id")
        is_notification = "id" not in request

        if method == "initialize":
            result = {
                "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
                "instructions": "工业设备故障诊断 MCP：备件/技师/工单/SCADA 工具。",
            }
            return None if is_notification else self._ok(req_id, result)

        if method in ("notifications/initialized", "initialized"):
            return None

        if method == "ping":
            return None if is_notification else self._ok(req_id, {})

        if method == "tools/list":
            return None if is_notification else self._ok(
                req_id, {"tools": self.registry.list_tools()})

        if method == "tools/call":
            name = params.get("name", "")
            arguments = params.get("arguments") or {}
            try:
                data = await self.registry.call(name, arguments)
            except ValueError as exc:
                return self._error(req_id, -32602, str(exc))
            except Exception as exc:                     # noqa: BLE001
                # 工具内部异常也按 MCP 约定返回 isError，避免服务端崩溃
                return self._ok(req_id, {"content": [{"type": "text",
                                                      "text": f"工具执行失败: {exc}"}],
                                         "isError": True})
            text = json.dumps(data, ensure_ascii=False, default=str)
            return self._ok(req_id, {"content": [{"type": "text", "text": text}],
                                     "isError": False})

        return self._error(req_id, -32601, f"Method not found: {method}")

    # ------------------------------------------------------------------
    async def handle_line(self, line: str) -> Optional[str]:
        """处理一行文本，返回待写出的 JSON（通知返回 None）。"""
        line = line.strip()
        if not line:
            return None
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            return json.dumps(self._error(None, -32700, "Parse error"))
        response = await self.handle(request)
        if response is None:
            return None
        return json.dumps(response, ensure_ascii=False)

    # ------------------------------------------------------------------
    async def serve(self, read_line: Callable[[], str],
                    write_line: Callable[[str], None]) -> None:
        """通用事件循环：便于 stdio、管道和单测注入。"""
        while True:
            line = await asyncio.to_thread(read_line)
            if not line:
                break
            out = await self.handle_line(line)
            if out is not None:
                write_line(out)


def run_stdio() -> None:
    """标准 MCP stdio 入口：一行请求、一行响应。"""
    server = McpServer()

    def read_line() -> str:
        return sys.stdin.readline()

    def write_line(text: str) -> None:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()

    asyncio.run(server.serve(read_line, write_line))


def selftest() -> int:
    """离线自检：初始化、工具发现、一次真实库存查询。"""
    server = McpServer()

    async def _run() -> int:
        init = await server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                    "params": {}})
        tools = await server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        call = await server.handle({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "erp_query_spare_inventory",
                       "arguments": {"part_no": "SP-INV-IGBT-03"}}})
        names = [t["name"] for t in tools["result"]["tools"]]
        print(json.dumps({"server": init["result"]["serverInfo"], "tools": names,
                          "inventory_ok": call["result"]["isError"] is False},
                         ensure_ascii=False))
        return 0 if len(names) >= 3 else 1

    return asyncio.run(_run())


def main() -> None:
    parser = argparse.ArgumentParser(description="工业故障诊断 MCP Server")
    parser.add_argument("--selftest", action="store_true", help="离线自检后退出")
    args = parser.parse_args()
    if args.selftest:
        raise SystemExit(selftest())
    run_stdio()


if __name__ == "__main__":
    main()
