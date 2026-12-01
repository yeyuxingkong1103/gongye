"""MCP 工具服务（工单03-4）：把诊断 Agent / 检索 / 工单 / 备件封装为 MCP 工具。

工具契约见 contracts/tools/*.json。启动：
    python -m industrial_diag.mcp.server
依赖 mcp>=1.0（FastMCP）。若 mcp 未安装，提供 stdio 最小兜底，保证可导入。
"""
from __future__ import annotations

from typing import Any

from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

_TOOLS: dict[str, Any] = {}


def _tool(name: str, desc: str, schema: dict, requires_approval: bool = False):
    def deco(fn):
        _TOOLS[name] = {"fn": fn, "desc": desc, "schema": schema,
                        "requires_approval": requires_approval}
        return fn
    return deco


@_tool("diagnose", "对设备故障描述进行智能诊断，返回根因/置信度/维修方案/工单建议", {
    "type": "object",
    "properties": {"query": {"type": "string", "description": "故障描述，含故障码/现象/设备"}},
    "required": ["query"],
})
def diagnose(query: str) -> dict:
    from industrial_diag.agent.graph import run_diagnostic_agent
    res = run_diagnostic_agent(query)
    return {
        "session_id": res.get("session_id"),
        "intent": res.get("intent"),
        "confidence": res.get("confidence"),
        "needs_human": res.get("needs_human"),
        "diagnosis": res.get("diagnosis"),
        "safety_check": res.get("safety_check"),
        "workorder": res.get("workorder_draft"),
        "dispatch": res.get("dispatch_result"),
        "trace_nodes": [t["node"] for t in res.get("trace", [])],
    }


@_tool("retrieve", "检索工业故障知识库，返回 top-k 证据与图谱推理", {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "top_k": {"type": "integer", "default": 3},
        "config": {"type": "string", "default": "hybrid", "enum": ["baseline", "hybrid"]},
    },
    "required": ["query"],
})
def retrieve(query: str, top_k: int = 3, config: str = "hybrid") -> dict:
    from industrial_diag.retrieval.hybrid import HybridRetriever
    r = HybridRetriever(config)
    res = r.retrieve_sync(query, top_k=top_k)
    return res.to_dict()


@_tool("query_spare", "查询备件库存（ERP mock/real）", {
    "type": "object",
    "properties": {
        "part_no": {"type": "string"},
        "warehouse": {"type": "string", "description": "库区，如 华东/华南/华北，可选"},
    },
    "required": ["part_no"],
})
def query_spare(part_no: str, warehouse: str | None = None) -> dict:
    from industrial_diag.agent.tools.erp import query_spare_stock
    return query_spare_stock(part_no, warehouse=warehouse)


@_tool("create_workorder", "从诊断结果创建维修工单", {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "diagnosis": {"type": "object"},
        "erp_stock": {"type": "object"},
        "scada": {"type": "object"},
        "needs_human": {"type": "boolean", "default": False},
        "high_risk": {"type": "boolean", "default": False},
    },
    "required": ["query"],
}, requires_approval=True)
def create_workorder(query: str, diagnosis: dict | None = None,
                     erp_stock: dict | None = None, scada: dict | None = None,
                     needs_human: bool = False, high_risk: bool = False) -> dict:
    from industrial_diag.workorder.service import create_from_diagnosis
    wo = create_from_diagnosis(query, diagnosis, erp_stock, scada,
                               needs_human=needs_human, high_risk=high_risk)
    return wo.to_dict()


@_tool("advance_workorder", "推进工单状态（已派工→已接单→处理中→已验收→已归档）", {
    "type": "object",
    "properties": {
        "workorder_id": {"type": "string"},
        "to_status": {"type": "string",
                      "enum": ["dispatched", "accepted", "in_progress", "completed", "verified", "archived"]},
        "by": {"type": "string", "default": "system"},
        "note": {"type": "string", "default": ""},
    },
    "required": ["workorder_id", "to_status"],
}, requires_approval=True)
def advance_workorder(workorder_id: str, to_status: str, by: str = "system",
                      note: str = "") -> dict:
    from industrial_diag.workorder.service import advance_status
    ok, reason, wo = advance_status(workorder_id, to_status, by=by, note=note)
    return {"ok": ok, "reason": reason, "workorder": wo.to_dict() if wo else None}


@_tool("query_workorder", "查询工单详情", {
    "type": "object",
    "properties": {"workorder_id": {"type": "string"}},
    "required": ["workorder_id"],
})
def query_workorder(workorder_id: str) -> dict:
    from industrial_diag.workorder.service import get
    wo = get(workorder_id)
    return wo.to_dict() if wo else {"error": "not found"}


@_tool("fetch_scada", "拉取 SCADA 实时测点（mock/real）", {
    "type": "object",
    "properties": {"query": {"type": "string", "description": "故障描述，用于推断设备/报警码"}},
    "required": ["query"],
})
def fetch_scada(query: str) -> dict:
    from industrial_diag.agent.tools.scada import fetch_scada as _f
    return _f(query)


def _build_annotations(requires_approval: bool):
    """构造 MCP ToolAnnotations（前向兼容：仅当库版本支持 requiresApproval 时设置）。"""
    try:
        from mcp.types import ToolAnnotations  # type: ignore
        fields = ToolAnnotations.model_fields
        if "requires_approval" in fields or "requiresApproval" in fields:
            return ToolAnnotations(requiresApproval=requires_approval) if requires_approval else None
    except Exception:  # noqa: BLE001
        pass
    return None


def _register(srv, name: str, meta: dict) -> None:
    """注册单个工具。

    审批声明双通道广播，确保任意 mcp 版本下写操作的 requiresApproval 都对客户端可见：
      1) annotations.requiresApproval（mcp 新版原生支持，前向兼容）；
      2) meta.requiresApproval（mcp 2.3.0 等旧版 ToolAnnotations 无此字段时的兜底广播）。
    真正的审批拦截在 ToolRouter（router.py）应用层强制执行，不依赖库版本。
    """
    requires_approval = bool(meta.get("requires_approval", False))
    annotations = _build_annotations(requires_approval)
    tool_meta = {"requiresApproval": True} if requires_approval else None
    try:
        srv.tool(name=name, description=meta["desc"],
                 annotations=annotations, meta=tool_meta)(meta["fn"])
    except TypeError:
        # 旧版 mcp 1.x：签名为 .tool(name, description, requires_approval=...)
        try:
            srv.tool(name=name, description=meta["desc"],
                     requires_approval=requires_approval)(meta["fn"])
        except TypeError:
            srv.tool(name=name, description=meta["desc"])(meta["fn"])


def build_mcp_server():
    """构建 MCP server，兼容 mcp 2.x（FastMCP 已改名 MCPServer）与 1.x（FastMCP）。"""
    instructions = "工业设备故障智能诊断与工单管理 Agent"
    try:
        from mcp.server.mcpserver import MCPServer  # type: ignore  # mcp 2.x
        srv = MCPServer("industrial_diagnostic_agent", instructions=instructions)
        for name, meta in _TOOLS.items():
            _register(srv, name, meta)
        logger.info("MCP server(mcp 2.x) 构建完成，工具: %s", list(_TOOLS))
        return srv
    except Exception as e:  # noqa: BLE001
        logger.info("mcp 2.x 不可用，回退 1.x: %s", e)
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore  # mcp 1.x
        srv = FastMCP("industrial_diagnostic_agent", instructions=instructions)
        for name, meta in _TOOLS.items():
            _register(srv, name, meta)
        logger.info("MCP server(mcp 1.x) 构建完成，工具: %s", list(_TOOLS))
        return srv
    except Exception as e:  # noqa: BLE001
        logger.error("mcp 未安装或版本不兼容，无法启动 MCP server: %s", e)
        return None


# 向后兼容别名
build_fastmcp = build_mcp_server


def main():
    srv = build_mcp_server()
    if srv is None:
        return
    try:
        srv.run()  # mcp 1.x / 部分 2.x 支持 stdio 默认传输
    except TypeError:
        # mcp 2.x 标准启动：stdio 传输
        import asyncio

        from mcp.server.stdio import stdio_server  # type: ignore

        async def _run():
            async with stdio_server() as (read, write):
                await srv.run(read, write)
        asyncio.run(_run())


if __name__ == "__main__":
    main()
