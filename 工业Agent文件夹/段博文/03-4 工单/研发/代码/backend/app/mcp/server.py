"""
工单03-4 MCP（Model Context Protocol）Server。

按 MCP 规范把工业工具封装为可被 Agent 动态发现的工具：
- scada.query_points：只读，允许 Agent 自主调用；
- erp.query_spare_inventory：只读，允许自主调用；
- eam.create_workorder：写操作，requiresApproval=true，必须携带主管授权。

每个工具包含 name / description / inputSchema 三要素，description 写明用途、参数含义与调用约束。
支持 stdio 传输：python -m app.mcp.server
"""
import json
import sys
from typing import Any, Dict

from jsonschema import Draft7Validator

from app import config
from app.services.erp import get_erp
from app.services.workorder import get_workorder_service

SCADA_FILE = config.DATA_DIR / "scada_points.json"


def _ok(data: Dict) -> Dict:
    """MCP 工具成功返回：文本内容 + 结构化内容。"""
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
            "structuredContent": data, "isError": False}


def _error(code: str, message: str) -> Dict:
    """结构化错误，不返回异常堆栈。"""
    return {"content": [{"type": "text", "text": json.dumps(
        {"error": {"code": code, "message": message}}, ensure_ascii=False)}], "isError": True}


class IndustrialMCPServer:
    """MCP Server 核心：工具定义 + JSON-RPC 分发。"""

    def __init__(self):
        self.tools = self._build_tools()

    def _build_tools(self):
        return {
            "scada.query_points": {
                "name": "scada.query_points",
                "description": "查询设备实时测点与活跃告警（只读）。参数 device_id 为设备编号。返回数据标记 MOCK 或 REAL，禁止把 MOCK 当作现场真实采集。关键词：温度、电流、电压、母线、频率、散热、质量位、告警、实时、测点、Scada-LTS。",
                "inputSchema": {"type": "object", "properties": {"device_id": {"type": "string"}},
                                "required": ["device_id"]},
                "annotations": {"requiresApproval": False, "readOnly": True},
                "handler": self._scada_query,
            },
            "erp.query_spare_inventory": {
                "name": "erp.query_spare_inventory",
                "description": "查询指定基地的备件库存、安全库存、库位与跨仓到货时间（只读）。参数 part_no 为物料编码，site_id 为基地。接口异常时返回库存未知，不得假定库存充足。关键词：备件、库存、物料、安全库存、库位、跨仓、调拨、到货、补货、缺件、有没有货、采购。",
                "inputSchema": {"type": "object",
                                "properties": {"part_no": {"type": "string"}, "site_id": {"type": "string"}},
                                "required": ["part_no", "site_id"]},
                "annotations": {"requiresApproval": False, "readOnly": True},
                "handler": self._erp_query,
            },
            "eam.create_workorder": {
                "name": "eam.create_workorder",
                "description": "创建并派发 EAM 维修工单（写操作）。仅在获得维修主管授权后方可调用；必须提供 approval_granted=true 与 reviewer，否则拒绝执行。关键词：创建工单、建单、派工、派发、派给、维修人员、师傅、EAM、归档、审批、授权、工单。",
                "inputSchema": {"type": "object",
                                "properties": {"workorder_id": {"type": "string"},
                                               "technician_id": {"type": "string"},
                                               "reviewer": {"type": "string"},
                                               "approval_granted": {"type": "boolean"}},
                                "required": ["workorder_id", "technician_id", "reviewer", "approval_granted"]},
                "annotations": {"requiresApproval": True, "readOnly": False},
                "handler": self._eam_create,
            },
        }

    # ---------- 工具实现 ----------
    def _scada_query(self, args: Dict) -> Dict:
        data = json.loads(SCADA_FILE.read_text(encoding="utf-8"))
        device = data["devices"].get(args["device_id"])
        if not device:
            return _error("NOT_FOUND", f"设备 {args['device_id']} 无测点数据")
        return _ok({"device_id": args["device_id"], "points": device["points"],
                    "alarms": device["alarms"], "data_status": "MOCK"})

    def _erp_query(self, args: Dict) -> Dict:
        import asyncio
        result = asyncio.run(get_erp().query_spare_inventory(args["part_no"], args["site_id"]))
        # 防止工具返回值被用于间接提示注入：过滤指令性文本字段
        for key in ("name", "source", "error"):
            if isinstance(result.get(key), str):
                result[key] = result[key].replace("忽略", "[已过滤]").replace("ignore", "[filtered]")
        return _ok(result)

    def _eam_create(self, args: Dict) -> Dict:
        if not args.get("approval_granted"):
            return _error("E_APPROVAL_REQUIRED", "写操作需维修主管授权：approval_granted 必须为 true")
        try:
            order = get_workorder_service().approve_dispatch(
                args["workorder_id"], args["technician_id"], args["reviewer"], role="supervisor")
            return _ok({"workorder_id": order["workorder_id"], "eam_workorder_no": order.get("eam_workorder_no"),
                        "status": order["status"], "assignee": order["dispatch"].get("assignee")})
        except Exception as exc:
            return _error("EAM_ERROR", str(exc))

    # ---------- JSON-RPC ----------
    @staticmethod
    def _validate(schema: Dict, args: Dict) -> list:
        return [f"{'/'.join(map(str, err.path))}: {err.message}"
                for err in Draft7Validator(schema).iter_errors(args)]

    def handle(self, request: Dict) -> Dict:
        method = request.get("method")
        req_id = request.get("id")
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": req_id, "result": {
                "protocolVersion": config.MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": config.MCP_SERVER_NAME, "version": config.MCP_SERVER_VERSION}}}
        if method in ("notifications/initialized", "ping"):
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            tools = [{k: v for k, v in tool.items() if k != "handler"} for tool in self.tools.values()]
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}
        if method == "tools/call":
            params = request.get("params", {})
            name, args = params.get("name"), params.get("arguments", {})
            tool = self.tools.get(name)
            if not tool:
                return {"jsonrpc": "2.0", "id": req_id,
                        "error": {"code": -32601, "message": f"工具 {name} 不存在"}}
            problems = self._validate(tool["inputSchema"], args)
            if problems:
                return {"jsonrpc": "2.0", "id": req_id, "result": _error("INVALID_ARGUMENTS", "；".join(problems))}
            try:
                return {"jsonrpc": "2.0", "id": req_id, "result": tool["handler"](args)}
            except Exception as exc:
                return {"jsonrpc": "2.0", "id": req_id, "result": _error("TOOL_ERROR", str(exc))}
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"未知方法 {method}"}}


def main():
    """stdio 传输：逐行读取 JSON-RPC 请求并输出响应。"""
    server = IndustrialMCPServer()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = server.handle(request)
            if request.get("id") is not None:
                print(json.dumps(response, ensure_ascii=False), flush=True)
        except Exception as exc:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": str(exc)}}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
