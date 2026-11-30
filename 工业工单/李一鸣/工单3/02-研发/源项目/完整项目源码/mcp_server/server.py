"""MCP JSON-RPC stdio transport with dynamic discovery and read/write separation."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import core

VERSION = "0.1.0"


def discover():
    rows = []
    for path in sorted((ROOT / "contracts" / "tools").glob("*.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        approval = row.pop("requiresApproval", False)
        row.pop("outputSchema", None)
        row["annotations"] = {"readOnlyHint": not approval, "destructiveHint": approval}
        row["_meta"] = {"requiresApproval": approval, "version": VERSION}
        rows.append(row)
    return rows


async def route(name, arguments):
    from jsonschema import validate

    tool = next((tool for tool in discover() if tool["name"] == name), None)
    if not tool:
        raise ValueError("unknown tool")
    validate(arguments, tool["inputSchema"])
    if name == "scada_get_point":
        return core.scada_snapshot(arguments["xid"])
    if name == "erp_query_inventory":
        return core.inventory(arguments["part_no"], arguments["site_id"])
    if name == "eam_create_and_dispatch":
        # The approval must already exist in trusted server-side storage.
        row = next(
            (
                row
                for row in core.read_jsonl(core.RUNTIME / "workorders.jsonl")
                if row["workorder_id"] == arguments["workorder_id"]
            ),
            None,
        )
        if (
            not row
            or not row.get("approval")
            or row["approval"].get("approval_id") != arguments["approval_id"]
            or row["approval"].get("decision") != "approve"
        ):
            raise PermissionError("主管审批记录不存在，拒绝写操作")
        if row["status"] != "DISPATCHED_SIMULATED":
            raise PermissionError("库存或状态未满足派工条件")
        return {
            "workorder_id": row["workorder_id"],
            "status": row["status"],
            "data_status": "MOCK",
            "idempotent": True,
        }
    raise ValueError("unimplemented tool")


async def handle(request):
    method = request.get("method")
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "industrial-tools-mock", "version": VERSION},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": discover()}
    if method == "tools/call":
        params = request.get("params", {})
        try:
            result = await route(params.get("name"), params.get("arguments", {}))
            return {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": False,
            }
        except Exception as exc:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False
                        ),
                    }
                ],
                "isError": True,
            }
    raise ValueError("method not found")


def main():
    for line in sys.stdin:
        request = None
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            response = {"jsonrpc": "2.0", "id": request["id"], "result": asyncio.run(handle(request))}
        except Exception as exc:
            response = {
                "jsonrpc": "2.0",
                "id": request.get("id") if isinstance(request, dict) else None,
                "error": {"code": -32603, "message": str(exc)},
            }
        print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
