#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 统一检索 HTTP API（标准库实现，教学演示用）。
提供 4 个接口：增强检索 / 黑话改写 / 图谱查询 / 评测运行。
生产环境请替换为 FastAPI + uvicorn 多 worker 部署。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
=============================================================================
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from enhanced_rag_service import EnhancedRAGService
from rag_evaluator import RAGEvaluator

BASE = Path(__file__).resolve().parent
SERVICE = EnhancedRAGService(BASE)
EVALUATOR = RAGEvaluator(SERVICE, BASE / "golden_test_set.jsonl",
                         BASE / "badcases.jsonl")


class APIServer(BaseHTTPRequestHandler):
    """HTTP 请求处理器：路由 4 个 POST 接口，统一 JSON 响应包络。"""

    def _reply(self, code: int, data: dict[str, Any], msg: str = "ok") -> None:
        """写回 JSON 响应（含 code/message/data/trace_id）。"""
        body = json.dumps({"code": code, "message": msg, "data": data,
                           "trace_id": f"tr-{self.request_number}"},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @property
    def request_number(self) -> int:
        """请求序号（用于 trace_id 演示）。"""
        return id(self) % 100000

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        """处理 POST：按 path 分发到对应接口。"""
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            path = self.path.split("?")[0]
            routes = {
                "/api/v1/retrieval/enhanced": self._enhanced,
                "/api/v1/slang/rewrite": self._rewrite,
                "/api/v1/graph/query": self._graph,
                "/api/v1/evaluation/run": self._evaluation,
            }
            handler = routes.get(path)
            if handler is None:
                self._reply(40001, {}, "未知接口")
                return
            handler(payload)
        except (ValueError, KeyError) as exc:
            self._reply(40001, {}, f"参数错误: {exc}")
        except Exception as exc:                 # noqa: BLE001 - API 边界兜底
            self._reply(50001, {}, f"内部错误: {exc}")

    def _enhanced(self, payload: dict[str, Any]) -> None:
        """增强检索接口。"""
        q = payload.get("query", "")
        if not q:
            self._reply(40001, {}, "query 必填")
            return
        result = SERVICE.search(q)
        self._reply(0, result)

    def _rewrite(self, payload: dict[str, Any]) -> None:
        """黑话改写接口。"""
        q = payload.get("query", "")
        if not q:
            self._reply(40001, {}, "query 必填")
            return
        r = SERVICE.rewriter.rewrite(q)
        self._reply(0, {"standard_query": r.standard_query,
                        "entities": r.entities, "candidates": r.candidates,
                        "injections": r.injections, "cache_hit": r.cache_hit,
                        "token_cost": r.token_cost})

    def _graph(self, payload: dict[str, Any]) -> None:
        """图谱查询接口。"""
        entities = payload.get("entities", [])
        if not entities:
            self._reply(40001, {}, "entities 必填")
            return
        ctx = SERVICE.graph.query_graph(entities)
        self._reply(0, ctx.to_dict())

    def _evaluation(self, payload: dict[str, Any]) -> None:
        """评测运行接口（返回已生成报告的核心指标）。"""
        report = EVALUATOR.run()
        self._reply(0, {k: report[k] for k in
                        ("generated_at", "cold", "warm", "hard_gate")})

    def log_message(self, fmt: str, *args: Any) -> None:
        """精简访问日志。"""
        print("[API]", self.address_string(), self.path, fmt % args)


def main() -> None:
    """启动 HTTP 服务。"""
    parser = argparse.ArgumentParser(description="工单03-2 统一检索 API")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), APIServer)
    print(f"统一检索 API 已启动: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        server.server_close()


if __name__ == "__main__":
    main()
