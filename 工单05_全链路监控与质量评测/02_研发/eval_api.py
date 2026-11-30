#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单05轻量评测 API 服务（标准库 http.server 实现）。
         提供健康检查、Trace查询、Badcase上报、评测执行、门禁状态四个接口。
         用于部署脚本启动与 JMeter 压测；生产环境应替换为 FastAPI 实现。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

from eval_gate import run_eval

HERE = Path(__file__).resolve().parent
TRACES = HERE / "traces.jsonl"
BADCASES = HERE / "badcases.jsonl"
REPORT = HERE / "eval_report.json"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """读取 jsonl 文件，不存在时返回空列表。"""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class EvalAPIHandler(BaseHTTPRequestHandler):
    """HTTP 请求处理器：路由到四类接口并统一返回 JSON。"""

    def log_message(self, fmt: str, *args: Any) -> None:
        """重写日志格式，输出到 stderr 便于日志重定向。"""
        print("[EvalAPI] " + fmt % args, flush=True)

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        """内部：发送 JSON 响应。"""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        """内部：解析请求体 JSON。"""
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        """处理 GET：健康检查 / Trace查询 / 门禁状态。"""
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/health":
            self._send(200, {"status": "ok", "data_source": "offline_annotated_demo"})
            return
        if path == "/api/v1/traces/query":
            q = parse_qs(parsed.query)
            fid = q.get("trace_id", [None])[0]
            dev = q.get("device_id", [None])[0]
            code = q.get("fault_code", [None])[0]
            wo = q.get("work_order_id", [None])[0]
            if not any([fid, dev, code, wo]):
                self._send(400, {"code": 400, "message": "至少提供一个查询条件"})
                return
            hits = [t for t in read_jsonl(TRACES)
                    if (not fid or t["trace_id"] == fid)
                    and (not dev or t["device_id"] == dev)
                    and (not code or t["fault_code"] == code)
                    and (not wo or t["work_order_id"] == wo)]
            self._send(200, {"code": 0, "message": "ok",
                             "data": {"total": len(hits), "traces": hits}})
            return
        if path.startswith("/api/v1/gates/"):
            sha = path.rsplit("/", 1)[-1]
            if not REPORT.exists():
                self._send(404, {"code": 404, "message": "无评测记录"})
                return
            report = json.loads(REPORT.read_text(encoding="utf-8"))
            gate = report.get("gate", {})
            match = report.get("commit_sha", "") == sha or sha == "latest"
            self._send(200 if match else 404, {
                "code": 0 if match else 404,
                "data": {"commit_sha": report.get("commit_sha"), "gate_result": gate.get("result"),
                         "ci_status": report.get("ci_status", {}).get("ci_status"),
                         "merge_allowed": gate.get("merge_allowed", False),
                         "tag_allowed": gate.get("tag_allowed", False)}})
            return
        self._send(404, {"code": 404, "message": "未知路径: " + path})

    def do_POST(self) -> None:
        """处理 POST：Badcase上报 / 评测执行。"""
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/v1/badcases":
            tid = body.get("trace_id", "")
            if not any(t["trace_id"] == tid for t in read_jsonl(TRACES)):
                self._send(404, {"code": 404, "message": "trace_id 不存在"})
                return
            cases = read_jsonl(BADCASES)
            seq = len(cases) + 1
            case = {"badcase_id": f"BC-API-{seq:04d}", "trace_id": tid,
                    "severity": body.get("severity", "P2"),
                    "defect_type": body.get("defect_type", "CODE_DRIFT"),
                    "title": body.get("title", ""), "query": body.get("query", ""),
                    "evidence": body.get("evidence", {}), "status": "DISCOVERED"}
            cases.append(case)
            BADCASES.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n",
                                encoding="utf-8")
            self._send(201, {"code": 0, "message": "created", "data": case})
            return
        if path == "/api/v1/evals":
            args = SimpleNamespace(
                dataset=body.get("dataset", "golden_test_set.jsonl"),
                mode=body.get("mode", "full"),
                commit_sha=body.get("commit_sha", "9f3a2c1"),
                model_version=body.get("model_version", "qwen2.5-72b-demo"),
                prompt_version=body.get("prompt_version", "prompt-v3.2"),
                kb_version=body.get("kb_version", "KB-v4.1"),
                baseline=body.get("baseline", ""), output="eval_report.json",
                inject_defects=body.get("inject_defects", []),
                inject_field_failures=body.get("inject_field_failures", []),
                inject_safety_violation=body.get("inject_safety_violation", False))
            report = run_eval(args)
            REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            self._send(200, {"code": 0, "message": "evaluated", "data": {
                "report_id": report["report_id"], "data_source": report["data_source"],
                "rag_metrics": report["rag"].get("metrics", {}),
                "agent_metrics": report["agent"].get("metrics", {}),
                "gate_result": report["gate"]["result"],
                "report_path": str(REPORT)}})
            return
        self._send(404, {"code": 404, "message": "未知路径: " + path})


class EvalAPIServer:
    """评测 API 服务封装：绑定地址与端口，启动阻塞式服务循环。"""

    def __init__(self, host: str = "127.0.0.1", port: int = 8055) -> None:
        """初始化服务。"""
        self.host = host
        self.port = port

    def start(self) -> None:
        """启动 HTTP 服务（阻塞运行，由部署脚本后台化）。"""
        server = ThreadingHTTPServer((self.host, self.port), EvalAPIHandler)
        print(f"[EvalAPI] listening on http://{self.host}:{self.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="工单05评测API服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8055)
    args = parser.parse_args()
    EvalAPIServer(args.host, args.port).start()
