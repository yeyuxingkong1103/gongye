"""
工单03-4 统一工具路由层：硬编码 Function Calling vs MCP 动态发现。

- HardcodedToolRouter：关键词规则直接映射工具（传统 Function Calling 做法）；
- MCPToolRouter：先通过 tools/list 动态发现工具，再按 description / inputSchema 选择并调用，
  调用轨迹中保留 discovery 过程，便于对比两种方案的 Tool Selection Accuracy 与代价。
"""
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Dict, List

from app.mcp.server import IndustrialMCPServer


class InProcessMCPClient:
    """进程内 MCP 客户端：用于接口演示与单元测试。"""

    def __init__(self):
        self.server = IndustrialMCPServer()
        self.trace: List[Dict] = []

    def request(self, method: str, params: Dict = None) -> Dict:
        payload = {"jsonrpc": "2.0", "id": str(uuid.uuid4())[:8], "method": method}
        if params is not None:
            payload["params"] = params
        started = time.perf_counter()
        response = self.server.handle(payload)
        self.trace.append({"method": method, "params": params,
                           "duration_ms": round((time.perf_counter() - started) * 1000, 2)})
        return response

    def initialize(self) -> Dict:
        return self.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                           "clientInfo": {"name": "03-4-agent", "version": "1.0.0"}})

    def list_tools(self) -> List[Dict]:
        return self.request("tools/list")["result"]["tools"]

    def call_tool(self, name: str, arguments: Dict) -> Dict:
        return self.request("tools/call", {"name": name, "arguments": arguments})["result"]


class StdioMCPClient:
    """真实 stdio 客户端：启动 MCP Server 子进程，验证可运行的 MCP 配置。"""

    def __init__(self):
        backend = Path(__file__).resolve().parents[2]
        self.proc = subprocess.Popen([sys.executable, "-m", "app.mcp.server"], cwd=str(backend),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                     encoding="utf-8", bufsize=1)

    def request(self, method: str, params: Dict = None) -> Dict:
        payload = {"jsonrpc": "2.0", "id": str(uuid.uuid4())[:8], "method": method}
        if params is not None:
            payload["params"] = params
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def close(self):
        self.proc.terminate()


class HardcodedToolRouter:
    """硬编码路由：本工单演示的传统 Function Calling 方案。"""

    RULES = [
        (["库存", "备件", "物料", "有没有货", "调拨"], "erp.query_spare_inventory"),
        (["测点", "温度", "电流", "电压", "SCADA", "实时", "告警"], "scada.query_points"),
        (["创建工单", "建单", "派工", "EAM", "派发"], "eam.create_workorder"),
    ]

    def select(self, query: str) -> str:
        for keywords, tool in self.RULES:
            if any(keyword.lower() in query.lower() for keyword in keywords):
                return tool
        return "erp.query_spare_inventory"


class MCPToolRouter:
    """MCP 动态发现路由。"""

    def __init__(self, client=None):
        self.client = client or InProcessMCPClient()
        self.client.initialize()
        self.tools = self.client.list_tools()
        self.trace: List[Dict] = []

    @staticmethod
    def _score(query: str, tool: Dict) -> float:
        """按工具名与 description 的语义重合度打分（中文按 2~3 元组匹配）。

        该评分只读取 MCP tools/list 返回的 name + description + inputSchema，
        不针对具体工具硬编码 if-else，因此新增工具无需改动路由代码。
        """
        import re
        text = (tool["name"] + " " + tool["description"] + " " +
                " ".join(tool.get("inputSchema", {}).get("properties", {}).keys())).lower()
        han = re.sub(r"[^\u4e00-\u9fa5a-z0-9]", "", query.lower())
        grams = set()
        for size in (2, 3):
            grams.update(han[i:i + size] for i in range(max(0, len(han) - size + 1)))
        score = 0.0
        for gram in grams:
            if gram in text:
                score += 0.6 if len(gram) == 2 else 1.0
        for token in re.findall(r"[a-z0-9_\-]+", query.lower()):
            if token in text:
                score += 1.2
        return score

    def select(self, query: str) -> Dict:
        scored = [(self._score(query, tool), tool) for tool in self.tools]
        scored.sort(key=lambda item: item[0], reverse=True)
        self.trace.append({"step": "discover", "tool_count": len(self.tools),
                           "candidates": [{"name": t["name"], "score": round(s, 3)} for s, t in scored]})
        return scored[0][1] if scored else {}

    def call(self, query: str, arguments: Dict = None) -> Dict:
        tool = self.select(query)
        started = time.perf_counter()
        arguments = arguments or self._default_args(tool["name"])
        result = self.client.call_tool(tool["name"], arguments)
        self.trace.append({"step": "call", "tool": tool["name"], "arguments": arguments,
                           "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                           "requires_approval": tool["annotations"].get("requiresApproval", False)})
        return {"tool": tool["name"], "arguments": arguments, "result": result}

    @staticmethod
    def _default_args(tool_name: str) -> Dict:
        if tool_name == "scada.query_points":
            return {"device_id": "EQ-PORT-CRANE-03"}
        if tool_name == "erp.query_spare_inventory":
            return {"part_no": "SP-INV-IGBT-03", "site_id": "East_China"}
        return {"workorder_id": "WO-DEMO", "technician_id": "T-1001",
                "reviewer": "王主管", "approval_granted": True}


def compare_routers(cases: List[Dict]) -> Dict:
    """同一组 Golden Test Case 对比两种路由的工具选择准确率。"""
    hardcoded = HardcodedToolRouter()
    mcp = MCPToolRouter()
    hard_hits = mcp_hits = 0
    details = []
    for case in cases:
        expected = case["expected_tool"]
        hard = hardcoded.select(case["query"])
        chosen = mcp.select(case["query"])["name"]
        hard_hits += int(hard == expected)
        mcp_hits += int(chosen == expected)
        details.append({"query": case["query"], "expected": expected,
                        "hardcoded": hard, "mcp": chosen,
                        "hardcoded_ok": hard == expected, "mcp_ok": chosen == expected})
    total = max(1, len(cases))
    return {
        "total": len(cases),
        "hardcoded_accuracy": round(hard_hits / total, 4),
        "mcp_accuracy": round(mcp_hits / total, 4),
        "details": details,
        "mcp_discovery_trace": mcp.trace[:3],
        "conclusion": "MCP 通过描述动态发现工具，新增工具无需改路由代码；代价是多一次 tools/list 调用与描述维护成本。",
    }
