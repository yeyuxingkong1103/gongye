#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-0 Mock HTTP 服务，使接口文档契约与 JMeter 脚本可实测
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：仅用 Python 标准库 http.server 实现，所有业务数据来自 ERR04 Mock 案例。
      接口：/health、综合诊断、端到端验收、一票否决核验、验收矩阵、工单追溯。
=============================================================================
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from acceptance_checker import AcceptanceChecker  # noqa: E402
from integration_report import IntegrationReport  # noqa: E402
from pipeline_orchestrator import PipelineOrchestrator  # noqa: E402
from veto_validator import VetoItemValidator  # noqa: E402

DEFAULT_QUESTION = ("主起升汇川变频器跳红灯报04，设备启动不了，"
                    "帮我分析原因，需要换什么备件，并安排维修人员")


class MockAPIHandler(BaseHTTPRequestHandler):
    """HTTP 请求处理器：按路径分发到各 Mock 接口，统一 JSON 响应。"""

    state: dict[str, Any] = {}  # 由 MockAPIServer 注入的共享状态（最新报告）

    def log_message(self, fmt: str, *args: Any) -> None:
        """精简访问日志，避免输出大量系统默认信息。"""
        sys.stderr.write("[MOCK_API] " + (fmt % args) + "\n")

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        """发送 JSON 响应，设置 UTF-8 与 CORS 头。"""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        """解析请求体 JSON；空体返回空字典。"""
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:
        """处理 GET：健康检查、验收矩阵、工单追溯。"""
        path = urlparse(self.path).path
        if path == "/health":
            self._send(200, {"status": "ok", "environment": "MOCK",
                             "service": "gongdan03-0-mock-api"})
        elif path == "/api/v1/acceptance/matrix":
            self._send(200, self.state.get("matrix", {"rows": [], "note": "尚无运行结果"}))
        elif path.startswith("/api/v1/trace/"):
            wo_id = unquote(path.split("/api/v1/trace/", 1)[1])
            chain = self.state.get("chain", [])
            self._send(200, {"workorder_id": wo_id, "trace_id": "TR-MOCK-14-20261127",
                             "chain": chain})
        else:
            self._send(404, {"code": "E_RUN_NOT_FOUND", "message": "未知路径", "details": {}})

    def do_POST(self) -> None:
        """处理 POST：综合诊断、端到端验收、一票否决核验。"""
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/v1/diagnose/comprehensive":
            self._diagnose(body)
        elif path == "/api/v1/acceptance/endtoend":
            self._endtoend(body)
        elif path == "/api/v1/acceptance/veto-check":
            self._veto(body)
        else:
            self._send(404, {"code": "E_RUN_NOT_FOUND", "message": "未知路径", "details": {}})

    def _diagnose(self, body: dict[str, Any]) -> None:
        """执行综合诊断并返回 15 动作轨迹（Mock）。"""
        question = body.get("question") or DEFAULT_QUESTION
        device = body.get("device_id") or "港口门机-主起升(MOCK)"
        inject = body.get("options", {}).get("inject") if isinstance(body.get("options"), dict) else None
        result = PipelineOrchestrator().run(question, device, inject=inject)
        payload = next((t["detail"]["json_payload"] for t in result["traces"]
                        if t["action_id"] == 9), {})
        self._send(200, {
            "run_id": "RUN-MOCK-20261127-0001", "case": result["case"],
            "environment": result["environment"], "data_disclaimer": result["data_disclaimer"],
            "diagnosis": payload, "actions": result["traces"], "next_step": "AUTO_DISPATCH",
        })

    def _endtoend(self, body: dict[str, Any]) -> None:
        """执行端到端综合验收，更新共享状态并返回总判定。"""
        question = body.get("question") or DEFAULT_QUESTION
        device = body.get("device_id") or "港口门机-主起升(MOCK)"
        result = PipelineOrchestrator().run(question, device)
        veto = VetoItemValidator().validate(result)
        actions = AcceptanceChecker().check_actions(result)
        matrix = AcceptanceChecker().check_matrix(result, veto)
        report = IntegrationReport().build(result, veto, actions, matrix)
        self.state["matrix"] = matrix
        self.state["chain"] = next((t["detail"]["chain"] for t in result["traces"]
                                    if t["action_id"] == 14), [])
        status = 200 if report["overall_passed"] else 422
        self._send(status, {
            "run_id": "RUN-MOCK-20261127-0001",
            "overall_passed": report["overall_passed"],
            "action_report": {"completed": actions["completed"], "total": actions["total"]},
            "veto_report": {"passed": veto["passed"], "failed_count": veto["failed_count"]},
            "conclusion": report["conclusion"],
        })

    def _veto(self, body: dict[str, Any]) -> None:
        """直接对传入轨迹执行一票否决核验（测试接口）。"""
        traces = body.get("traces")
        if not isinstance(traces, list):
            self._send(400, {"code": "E_400_BAD_REQUEST", "message": "traces 必须为数组",
                             "details": {}})
            return
        self._send(200, VetoItemValidator().validate({"traces": traces, "environment": "MOCK"}))


class MockAPIServer:
    """Mock HTTP 服务封装：绑定端口、注入共享状态并启动。"""

    def __init__(self, host: str = "127.0.0.1", port: int = 18080) -> None:
        """初始化服务与共享状态。"""
        self.server = ThreadingHTTPServer((host, port), MockAPIHandler)
        MockAPIHandler.state = {}

    def start(self) -> None:
        """阻塞式启动服务，Ctrl+C 优雅退出。"""
        print(f"Mock API 已启动: http://{self.server.server_address[0]}:"
              f"{self.server.server_address[1]}/health", flush=True)
        try:
            self.server.serve_forever()
        except KeyboardInterrupt:
            self.server.server_close()


def main() -> None:
    """命令行入口。"""
    MockAPIServer().start()


if __name__ == "__main__":
    main()
