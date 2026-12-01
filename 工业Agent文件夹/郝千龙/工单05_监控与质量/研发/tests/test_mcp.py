# -*- coding: utf-8 -*-
"""MCP Server 与 Tool Selection 自动化测试（工单 03-4）。"""

import asyncio
import unittest

from src.mcp.registry import ToolRegistry
from src.mcp.selector import ToolSelector, build_cases
from src.mcp.server import McpServer
from src.mcp.toolbox import ToolBox, build_registry


class TestMcpRegistry(unittest.TestCase):
    """注册表动态发现与参数校验。"""

    @classmethod
    def setUpClass(cls):
        cls.registry = build_registry(ToolBox())
        cls.server = McpServer(cls.registry)

    def test_tools_discovered(self):
        tools = self.registry.list_tools()
        self.assertGreaterEqual(len(tools), 3)
        names = {t["name"] for t in tools}
        self.assertIn("erp_query_spare_inventory", names)
        self.assertIn("workorder_create", names)
        for tool in tools:
            self.assertIn("inputSchema", tool)
            self.assertIn("description", tool)

    def test_inventory_query_returns_mock_flag(self):
        result = asyncio.run(self.registry.call(
            "erp_query_spare_inventory", {"part_no": "SP-INV-IGBT-03"}))
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["stock_data_status"], "MOCK")

    def test_unknown_tool_raises(self):
        with self.assertRaises(ValueError):
            asyncio.run(self.registry.call("not_exists", {}))

    def test_missing_required_argument(self):
        with self.assertRaises(ValueError):
            asyncio.run(self.registry.call("erp_query_spare_inventory", {}))

    def test_initialize_and_tools_list(self):
        init = asyncio.run(self.server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
        self.assertEqual(init["result"]["serverInfo"]["name"], "industrial-fault-agent")
        listing = asyncio.run(self.server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
        self.assertGreaterEqual(len(listing["result"]["tools"]), 3)

    def test_tools_call_returns_content(self):
        resp = asyncio.run(self.server.handle({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "knowledge_stats", "arguments": {}}}))
        self.assertFalse(resp["result"]["isError"])
        self.assertEqual(resp["result"]["content"][0]["type"], "text")

    def test_method_not_found(self):
        resp = asyncio.run(self.server.handle(
            {"jsonrpc": "2.0", "id": 4, "method": "unknown/method"}))
        self.assertEqual(resp["error"]["code"], -32601)

    def test_notification_has_no_response(self):
        resp = asyncio.run(self.server.handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertIsNone(resp)

    def test_parse_error(self):
        out = asyncio.run(self.server.handle_line("{bad json"))
        self.assertIn("-32700", out)


class TestToolSelection(unittest.TestCase):
    """工具路由准确率与澄清行为。"""

    def test_all_cases_correct(self):
        selector = ToolSelector()
        for case in build_cases():
            result = selector.select(case["query"])
            self.assertEqual(result["selected"], case["expected"], case["query"])

    def test_out_of_scope_requires_clarification(self):
        result = ToolSelector().select("今天天气怎么样")
        self.assertIsNone(result["selected"])
        self.assertEqual(result["confidence"], 0.0)


if __name__ == "__main__":
    unittest.main()
