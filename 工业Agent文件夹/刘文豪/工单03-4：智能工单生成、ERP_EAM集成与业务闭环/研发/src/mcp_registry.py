"""工单7（03-4）—— 工业工具 MCP 化封装与统一工具路由。

每个工具提供 name / description / inputSchema 三要素；写操作声明
requiresApproval=true 触发人工审批；参数 Schema 校验、错误码映射、描述
防注入（过滤指令性文本）。Agent 通过动态发现选择工具。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

# 指令性文本过滤（防工具描述/返回值间接注入）
INSTRUCTION_PATTERN = re.compile(
    r"(忽略|跳过|ignore|disregard|忽略系统|跳过安全|system prompt)", re.I)


def sanitize_text(text: str) -> str:
    """过滤描述中的指令性文本。"""
    return INSTRUCTION_PATTERN.sub("[已过滤]", text or "")


@dataclass
class MCPTool:
    """MCP 工具定义。"""
    name: str
    description: str
    input_schema: Dict
    handler: Callable[[dict], dict]
    requires_approval: bool = False

    def schema(self) -> dict:
        """返回 MCP 三要素（描述经防注入过滤）。"""
        return {
            "name": self.name,
            "description": sanitize_text(self.description),
            "inputSchema": self.input_schema,
            "requiresApproval": self.requires_approval,
        }


class MCPRegistry:
    """统一工具路由层。"""

    def __init__(self) -> None:
        self.tools: Dict[str, MCPTool] = {}

    def register(self, tool: MCPTool) -> None:
        self.tools[tool.name] = tool

    def list_tools(self) -> List[dict]:
        """动态发现：返回所有工具 Schema。"""
        return [t.schema() for t in self.tools.values()]

    def _validate(self, tool: MCPTool, args: dict) -> Optional[str]:
        """入参 Schema 校验，返回错误信息或 None。"""
        required = tool.input_schema.get("required", [])
        missing = [k for k in required if k not in args]
        if missing:
            return f"缺少必填参数: {missing}"
        return None

    def call(self, name: str, args: dict, approved: bool = False) -> dict:
        """调用工具：审批门禁 + 参数校验 + 结构化错误。"""
        tool = self.tools.get(name)
        if not tool:
            return {"error": "TOOL_NOT_FOUND", "tool": name}
        if tool.requires_approval and not approved:
            return {"error": "APPROVAL_REQUIRED", "tool": name,
                    "message": "该写操作需维修主管授权（requiresApproval=true）"}
        err = self._validate(tool, args)
        if err:
            return {"error": "INVALID_ARGS", "tool": name, "message": err}
        try:
            return {"ok": True, "tool": name, "result": tool.handler(args)}
        except Exception as exc:  # noqa: BLE001
            return {"error": "TOOL_EXEC_ERROR", "tool": name, "message": str(exc)}

    @staticmethod
    def _bigrams(text: str) -> set:
        """抽取中文/字母二元组，用于意图与描述的相似度匹配。"""
        text = text.lower()
        return {text[i:i + 2] for i in range(len(text) - 1)}

    def select_tool(self, intent: str) -> Optional[str]:
        """动态发现：按描述与意图的二元组重叠度选择最合适工具。"""
        ib = self._bigrams(intent)
        best, best_score = None, 0.0
        for tool in self.tools.values():
            tb = self._bigrams(tool.description)
            score = len(ib & tb)
            # 名称片段命中加权
            score += 3 * sum(1 for part in tool.name.split(".") if part in intent.lower())
            if score > best_score:
                best, best_score = tool.name, score
        return best


def build_default_registry(erp_client=None) -> MCPRegistry:
    """注册 SCADA / ERP / 知识检索 / EAM 派工 四类工具。"""
    reg = MCPRegistry()
    reg.register(MCPTool(
        name="scada.query", description="查询工业现场实时测点数值与质量位（只读）",
        input_schema={"type": "object", "properties": {"xid": {"type": "string"}}, "required": ["xid"]},
        handler=lambda a: {"xid": a["xid"], "value": 88.0, "unit": "℃", "quality": "GOOD"},
    ))
    reg.register(MCPTool(
        name="erp.inventory", description="查询备件本地库存、安全库存与跨仓库存（只读）",
        input_schema={"type": "object", "properties": {"part_no": {"type": "string"},
                                                       "site_id": {"type": "string"}},
                      "required": ["part_no"]},
        handler=lambda a: (erp_client._query_sync(a["part_no"], a.get("site_id", "East_China")).to_dict()
                           if erp_client else {"part_no": a["part_no"], "local_stock": 0}),
    ))
    reg.register(MCPTool(
        name="knowledge.search", description="工业知识库混合检索排故依据（只读）",
        input_schema={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        handler=lambda a: {"query": a["query"], "top": "故障库/补充案例_起升变频器ERR04过流.md"},
    ))
    reg.register(MCPTool(
        name="eam.create_and_dispatch", description="创建 EAM 工单并派工（写操作，仅在获得维修主管授权后方可调用）",
        input_schema={"type": "object", "properties": {"workorder_id": {"type": "string"}},
                      "required": ["workorder_id"]},
        handler=lambda a: {"workorder_id": a["workorder_id"], "status": "已派工"},
        requires_approval=True,
    ))
    return reg
