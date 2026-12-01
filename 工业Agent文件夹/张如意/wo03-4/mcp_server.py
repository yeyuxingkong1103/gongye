"""工单03-4 MCP Server（stdio transport，JSON-RPC 2.0，按行分隔）。

启动（由 MCP Client 拉起，一般不手工运行）：
    python wo03-4/mcp_server.py

支持：
- initialize / notifications/initialized
- tools/list（动态发现，返回 name/description/inputSchema + requiresApproval 注解）
- tools/call（调用统一工具路由；写操作 _approval=true 才放行）
- ping

stdout 只输出 JSON-RPC 消息；日志写 stderr。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

WO = Path(__file__).resolve().parent
DELIVERY = WO.parent
for _p in (str(DELIVERY), str(WO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from mcp import TOOLS, ToolRouter  # noqa: E402

# Windows 默认 GBK：stdio JSON-RPC 必须强制 UTF-8，否则客户端解码失败
for _stream in (sys.stdin, sys.stdout):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

PROTOCOL = "2024-11-05"
SERVER_INFO = {"name": "industrial-maintenance-tools", "version": "1.0.0"}
ROUTER = ToolRouter()


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(mid, result) -> None:
    _send({"jsonrpc": "2.0", "id": mid, "result": result})


def _error(mid, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})


def handle(msg: dict) -> None:
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}
    if method == "initialize":
        _result(mid, {"protocolVersion": PROTOCOL,
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": SERVER_INFO})
    elif method in ("notifications/initialized", "initialized"):
        return
    elif method == "ping":
        _result(mid, {})
    elif method == "tools/list":
        tools = []
        for t in TOOLS:
            tools.append({
                "name": t["name"], "description": t["description"],
                "inputSchema": t["inputSchema"],
                "annotations": {"requiresApproval": t["requiresApproval"],
                                "domain": t.get("domain")},
            })
        _result(mid, {"tools": tools})
    elif method == "tools/call":
        name = params.get("name")
        args = dict(params.get("arguments") or {})
        user = args.pop("_user", "agent")
        approval = bool(args.pop("_approval", False))
        if not name:
            _error(mid, -32602, "tools/call 缺少 name")
            return
        res = ROUTER.call(name, args, user=user, approval=approval)
        _result(mid, {"content": [{"type": "text",
                                   "text": json.dumps(res, ensure_ascii=False)}],
                      "isError": not bool(res.get("ok"))})
    else:
        if mid is not None:
            _error(mid, -32601, f"Method not found: {method}")


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _error(None, -32700, f"Parse error: {exc}")
            continue
        try:
            handle(msg)
        except Exception as exc:  # noqa: BLE001
            print(f"[mcp_server] error: {exc}", file=sys.stderr)
            if msg.get("id") is not None:
                _error(msg["id"], -32603, f"Internal error: {type(exc).__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
