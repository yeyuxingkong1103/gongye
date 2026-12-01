# -*- coding: utf-8 -*-
"""MCP 服务：JSON-RPC 2.0（stdio），暴露 query_equipment / query_spare / dispatch_order。"""
import json, sys
from src.erp import query_stock
from src.eam import dispatch

TOOLS = [
    {"name": "query_equipment", "description": "查询设备台账与关键度",
     "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}}, "required": ["asset_id"]}},
    {"name": "query_spare", "description": "查询备件库存（只读）",
     "inputSchema": {"type": "object", "properties": {"material_no": {"type": "string"}}, "required": ["material_no"]}},
    {"name": "dispatch_order", "description": "向 EAM 派发工单（写操作，需幂等键）",
     "inputSchema": {"type": "object", "properties": {"order_no": {"type": "string"}, "asset_id": {"type": "string"},
                                                      "assignee_group": {"type": "string"},
                                                      "idempotency_key": {"type": "string"}},
                     "required": ["order_no", "asset_id", "assignee_group"]}},
]

ASSETS = {"EQ-PORT-CRANE-03": {"asset_name": "港口门机 3 号主起升", "criticality": "A", "line": "港口物流"},
          "EQ-MINE-HOIST-01": {"asset_name": "矿井提升机 1 号", "criticality": "A", "line": "矿山提升"}}


class Order:
    pass


def call_tool(name, args):
    if name == "query_equipment":
        a = ASSETS.get(args["asset_id"])
        return a or {"error": "not_found"}
    if name == "query_spare":
        return query_stock(args["material_no"])
    if name == "dispatch_order":
        o = Order()
        o.order_no = args["order_no"]; o.asset_id = args["asset_id"]
        o.assignee_group = args["assignee_group"]; o.idempotency_key = args.get("idempotency_key", "")
        return dispatch(o)
    raise KeyError(name)


def handle(req):
    method, params, rid = req.get("method"), req.get("params", {}), req.get("id")
    if method == "initialize":
        result = {"serverInfo": {"name": "ifd-agent-mcp", "version": "1.0.0"},
                  "capabilities": {"tools": {}}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            result = {"content": [{"type": "text", "text": json.dumps(
                call_tool(params["name"], params.get("arguments", {})), ensure_ascii=False)}]}
        except KeyError:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "invalid params"}}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        print(json.dumps(handle(json.loads(line)), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    serve()
