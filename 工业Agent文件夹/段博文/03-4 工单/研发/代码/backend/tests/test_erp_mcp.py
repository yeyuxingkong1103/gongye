"""03-4 单元测试：ERP 异常降级、MCP 工具协议与写操作审批。"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mcp.router import HardcodedToolRouter, MCPToolRouter, compare_routers
from app.mcp.server import IndustrialMCPServer
from app.services.dispatch import get_dispatch
from app.services.erp import get_erp


def test_erp_shortage_and_transfer_draft():
    result = asyncio.run(get_erp().query_spare_inventory("SP-INV-IGBT-03", "East_China"))
    assert result["is_shortage"] is True
    assert result["stock_status"] == "SHORTAGE"
    assert result["cross_warehouse"]
    draft = get_erp().build_transfer_draft(result, "East_China")
    assert draft["status"] == "DRAFT" and draft["requires_approval"] is True


def test_erp_failure_returns_unknown():
    result = asyncio.run(get_erp().query_spare_inventory("SP-INV-IGBT-03", "East_China", scenario="fail"))
    assert result["stock_status"] == "UNKNOWN"
    assert result["block_dispatch"] is True
    assert result["is_shortage"] is None


def test_dispatch_excludes_unqualified():
    result = get_dispatch().recommend("East_China", "加速运行过电流", ["低压电工作业证"])
    names = [c["name"] for c in result["candidates"]]
    assert "赵磊" not in names  # 无证书，硬过滤
    assert all(c["score"] > 0 for c in result["candidates"])


def test_mcp_tools_discovery_and_schema():
    server = IndustrialMCPServer()
    response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = response["result"]["tools"]
    assert len(tools) == 3
    write_tools = [t for t in tools if t["annotations"]["requiresApproval"]]
    assert write_tools and write_tools[0]["name"] == "eam.create_workorder"
    assert all("inputSchema" in tool for tool in tools)


def test_mcp_write_requires_approval():
    server = IndustrialMCPServer()
    response = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                              "params": {"name": "eam.create_workorder",
                                         "arguments": {"workorder_id": "X", "technician_id": "T-1001",
                                                       "reviewer": "王主管", "approval_granted": False}}})
    assert response["result"]["isError"] is True
    assert "E_APPROVAL_REQUIRED" in response["result"]["content"][0]["text"]


def test_mcp_invalid_arguments():
    server = IndustrialMCPServer()
    response = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                              "params": {"name": "erp.query_spare_inventory", "arguments": {}}})
    assert response["result"]["isError"] is True
    assert "INVALID_ARGUMENTS" in response["result"]["content"][0]["text"]


def test_router_selection_comparison():
    mcp = MCPToolRouter()
    assert mcp.select("查一下 IGBT 模块库存")["name"] == "erp.query_spare_inventory"
    assert mcp.select("母线电压实时测点")["name"] == "scada.query_points"
    assert mcp.select("主管审批后派工到 EAM")["name"] == "eam.create_workorder"
    assert HardcodedToolRouter().select("查一下 IGBT 模块库存") == "erp.query_spare_inventory"
