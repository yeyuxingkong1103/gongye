# -*- coding: utf-8 -*-
"""MCP Server stdio 启动器（JSON-RPC over stdin/stdout）。

用法：
    PYTHONPATH=研发/src python3 部署/scripts/mcp_server_stdio.py
客户端可发送：
    {"jsonrpc":"2.0","id":1,"method":"tools/list"}
    {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{...}}
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo034.mcp.server import MCPServer  # noqa: E402
from wo034.orchestrator.runtime import Runtime  # noqa: E402


async def main() -> None:
    server = MCPServer(Runtime().registry, name="wo034-industrial-mcp")
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        print(await server.handle_line(line), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
