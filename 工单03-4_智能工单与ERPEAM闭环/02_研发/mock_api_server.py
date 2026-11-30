#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：教学演示 HTTP 服务，暴露接口文档中的 5 个 API，供 start.sh 与 JMeter 压测使用。
零第三方依赖（标准库 http.server）；所有数据 Mock，不对外网开放。
运行：python 02_研发/mock_api_server.py [--port 8080]
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from config import MOCK_TECHNICIANS
from eam_dispatch_service import EAMDispatchService
from erp_inventory_tool import ERPInventoryTool
from mcp_tool_server import MCPToolServer
from mock_storage import InMemoryMongoDB, InMemoryMySQL, InMemoryRedis, PerformanceMonitor
from state_machine import StateMachine
from workorder_generator import WorkorderGenerator

PORT = 8080


class APIServices:
    """聚合业务服务，供 HTTP 处理器调用（进程内单例）。"""

    def __init__(self) -> None:
        """初始化内存存储与全部服务。"""
        self.mysql = InMemoryMySQL()
        self.redis = InMemoryRedis()
        self.mongo = InMemoryMongoDB()
        self.monitor = PerformanceMonitor()
        self.generator = WorkorderGenerator(self.mysql, self.redis, self.mongo)
        self.sm = StateMachine(self.mysql, self.mongo, self.redis)
        self.erp = ERPInventoryTool(self.mongo, self.redis, self.monitor)
        self.eam = EAMDispatchService(self.sm, self.mongo)
        self.mcp = MCPToolServer()
        self.mcp.register_defaults(
            erp_query=lambda a: asyncio.run(self.erp.query_spare_inventory(
                a["part_no"], a["site_id"])))

    def generate(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/workorder/v1/generate。"""
        return self.generator.generate(body.get("diagnosis_json", {}),
                                       body.get("operator", "api"))

    def erp_query(self, params: dict[str, list[str]]) -> dict[str, Any]:
        """GET /api/erp/v1/spares/query。"""
        part = params.get("part_no", [""])[0]
        site = params.get("site_id", [""])[0]
        return asyncio.run(self.erp.query_spare_inventory(part, site))

    def dispatch(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/eam/v1/workorder/create_and_dispatch。"""
        wid = body.get("workorder_id", "")
        wo = self.mysql.get(wid) or {"workorder_id": wid, "site_id": "East_China",
                                     "assignee_skills_required": ["IGBT", "变频器"]}
        return self.eam.create_and_dispatch(
            wid, body.get("candidates") or MOCK_TECHNICIANS, wo,
            body.get("approved_by"), body.get("approval_conclusion", ""),
            body.get("role", "viewer"), body.get("stock_result"))

    def mcp_call(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/mcp/v1/tools/call。"""
        return self.mcp.call_tool(body.get("name", ""), body.get("arguments", {}),
                                  body.get("approved_by"), body.get("role", "viewer"))


class MockAPIHandler(BaseHTTPRequestHandler):
    """HTTP 路由与统一 JSON 响应。"""

    services: APIServices

    def log_message(self, fmt: str, *args: Any) -> None:
        """精简访问日志，避免压测时刷屏。"""
        sys.stderr.write("[HTTP] " + (fmt % args) + "\n")

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        """发送 JSON 响应。"""
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        """读取并解析请求体。"""
        length = int(self.headers.get("Content-Length", "0"))
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:
        """GET /health 与 GET /api/erp/v1/spares/query。"""
        path = urlparse(self.path).path
        if path == "/health":
            self._send(200, {"status": "UP", "data_status": "MOCK"})
        elif path == "/api/erp/v1/spares/query":
            self._send(200, self.services.erp_query(parse_qs(urlparse(self.path).query)))
        else:
            self._send(404, {"code": "ERR_NOT_FOUND"})

    def do_POST(self) -> None:
        """工单生成 / EAM 派工 / MCP 工具发现与调用。"""
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/workorder/v1/generate":
            self._send(200, self.services.generate(body))
        elif path == "/api/eam/v1/workorder/create_and_dispatch":
            self._send(200, self.services.dispatch(body))
        elif path == "/api/mcp/v1/tools/list":
            self._send(200, {"tools": self.services.mcp.tools_list()})
        elif path == "/api/mcp/v1/tools/call":
            self._send(200, self.services.mcp_call(body))
        else:
            self._send(404, {"code": "ERR_NOT_FOUND"})


def main() -> None:
    """启动 HTTP 服务（仅监听 127.0.0.1）。"""
    parser = argparse.ArgumentParser(description="工单03-4 Mock API Server")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    MockAPIHandler.services = APIServices()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), MockAPIHandler)
    print(f"Mock API Server 启动: http://127.0.0.1:{args.port}/health  data_status=MOCK", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("收到中断，服务退出")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
