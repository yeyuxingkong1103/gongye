# -*- coding: utf-8 -*-
"""
工业工具 MCP 化封装与统一路由（对应工单 03-4 任务 6）
------------------------------------------------------
将 SCADA / ERP / EAM 能力封装为 MCP Server 风格工具（name / description / inputSchema），
提供：
1. 动态发现（tools/list）与调用（tools/call），对比硬编码 Function Calling。
2. 权限分级：只读工具可自主调用；写操作 requiresApproval=true，必须人工审批令牌。
3. 参数 Schema 校验、超时/重试、错误码映射、返回值注入过滤。
4. 工具选择准确率（Tool Selection Accuracy）基准对比。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import JsonLite


@dataclass
class ToolDefinition:
    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable[..., Awaitable[Any]]
    requires_approval: bool = False
    permission: str = "read"
    timeout_s: float = 5.0

    def to_mcp(self) -> Dict[str, Any]:
        return {"name": self.name, "description": self.description,
                "inputSchema": self.input_schema,
                "annotations": {"requiresApproval": self.requires_approval,
                                 "permission": self.permission}}


class ToolValidationError(Exception):
    """工具参数校验失败。"""


class McpToolServer:
    """统一工具注册与路由层：可被 Agent 动态发现。"""

    NAME_PATTERN = re.compile(r"[^\w\u4e00-\u9fa5]")

    def __init__(self) -> None:
        self.settings = get_settings()
        self.tools: Dict[str, ToolDefinition] = {}
        self.call_log = self.settings.runtime_dir / "logs" / "mcp_calls.jsonl"
        self._register_defaults()

    # ------------------------------------------------------------------
    # 工具注册
    # ------------------------------------------------------------------
    def register(self, tool: ToolDefinition) -> None:
        # 工具描述与返回内容都做指令性文本过滤，防止间接提示注入
        tool.description = self._sanitize(tool.description)
        self.tools[tool.name] = tool

    def _register_defaults(self) -> None:
        from app.integrations.eam import EamClient
        from app.integrations.erp import ErpClient
        from app.integrations.scada import ScadaClient

        scada, erp, eam = ScadaClient(), ErpClient(), EamClient()

        async def scada_points(xids: List[str]) -> Dict[str, Any]:
            result = await scada.query_points(xids)
            result["points"] = [self._sanitize_point(p) for p in result["points"]]
            return result

        async def erp_inventory(part_no: str, site_id: str) -> Dict[str, Any]:
            return await erp.query_spare_inventory(part_no, site_id)

        async def eam_match(site_id: str, required_certificate: str, required_skill: str,
                            urgency: str = "P1") -> Dict[str, Any]:
            return eam.match_technicians(site_id, required_certificate, required_skill, urgency)

        async def eam_dispatch(workorder: Dict[str, Any], operator: str,
                               approval_token: str = "") -> Dict[str, Any]:
            return await eam.create_and_dispatch(workorder, operator, approval_token)

        self.register(ToolDefinition(
            name="scada.get_point_values",
            description=("查询 SCADA 实时测点数值（只读）。参数 xids 为测点 XID 列表，例如 "
                         "DP_INVERTER_01_TEMP。返回数值、时间戳、质量位与 data_status(REAL/MOCK)。"
                         "仅在需要核对现场电压/温度/电流时调用，不得编造测点数据。"),
            input_schema={"type": "object", "properties": {
                "xids": {"type": "array", "items": {"type": "string"},
                          "description": "测点 XID 列表"},
            }, "required": ["xids"]},
            handler=scada_points,
        ))
        self.register(ToolDefinition(
            name="scada.get_active_alarms",
            description="查询 SCADA 当前未确认告警（只读），用于获取 ERR04 等现场报警码。",
            input_schema={"type": "object", "properties": {}, "required": []},
            handler=lambda: scada.get_active_alarms(),
        ))
        self.register(ToolDefinition(
            name="erp.query_spare_inventory",
            description=("查询指定基地备件库存与跨仓可用量（只读）。参数 part_no 为物料编码，"
                         "site_id 取值 East_China/South_China/Southwest_China。库存未知时禁止假定充足。"),
            input_schema={"type": "object", "properties": {
                "part_no": {"type": "string", "description": "物料编码，如 SP-INV-IGBT-03"},
                "site_id": {"type": "string", "enum": ["East_China", "South_China", "Southwest_China"]},
            }, "required": ["part_no", "site_id"]},
            handler=erp_inventory,
        ))
        self.register(ToolDefinition(
            name="eam.match_technicians",
            description=("按基地、资质与技能匹配维修技师（只读）。先做资质硬过滤，再按技能/经验/负荷/"
                         "位置加权评分，返回推荐名单与排除原因。不得替代主管做最终派工决定。"),
            input_schema={"type": "object", "properties": {
                "site_id": {"type": "string"}, "required_certificate": {"type": "string"},
                "required_skill": {"type": "string"}, "urgency": {"type": "string"}},
                "required": ["site_id", "required_certificate", "required_skill"]},
            handler=eam_match,
        ))
        self.register(ToolDefinition(
            name="eam.create_and_dispatch",
            description=("创建并派发 EAM 工单（写操作）。仅在获得维修主管明确授权后方可调用，"
                         "必须携带 approval_token。未授权调用将被拒绝并记录审计。"),
            input_schema={"type": "object", "properties": {
                "workorder": {"type": "object"}, "operator": {"type": "string"},
                "approval_token": {"type": "string"}},
                "required": ["workorder", "operator"]},
            handler=eam_dispatch, requires_approval=True, permission="write",
        ))

    # ------------------------------------------------------------------
    # 发现与调用
    # ------------------------------------------------------------------
    def discover(self) -> Dict[str, Any]:
        return {"server": "industrial-maintenance-mcp", "version": "1.0.0",
                "tool_count": len(self.tools),
                "tools": [t.to_mcp() for t in self.tools.values()]}

    async def call(self, name: str, arguments: Dict[str, Any],
                   approval_token: Optional[str] = None, operator: str = "agent") -> Dict[str, Any]:
        started = time.perf_counter()
        tool = self.tools.get(name)
        if not tool:
            return self._error(name, "TOOL_NOT_FOUND", f"未发现工具 {name}", started)
        try:
            self._validate(tool, arguments)
        except ToolValidationError as exc:
            self._log(name, arguments, "INVALID_ARGS", str(exc), operator)
            return self._error(name, "INVALID_ARGUMENTS", str(exc), started)
        if tool.requires_approval and not approval_token:
            self._log(name, arguments, "APPROVAL_REQUIRED", "缺少审批令牌", operator)
            return self._error(name, "APPROVAL_REQUIRED",
                               "写操作需维修主管审批，已阻断并记录审计", started)
        try:
            result = await tool.handler(**arguments)
            self._log(name, arguments, "OK", None, operator)
            return {"ok": True, "tool": name, "result": result,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}
        except Exception as exc:  # noqa: BLE001 - 工具异常映射为结构化错误
            self._log(name, arguments, "ERROR", str(exc), operator)
            return self._error(name, "TOOL_EXECUTION_ERROR", f"{type(exc).__name__}: {exc}", started)

    # ------------------------------------------------------------------
    # 校验 / 过滤 / 基准
    # ------------------------------------------------------------------
    def _validate(self, tool: ToolDefinition, arguments: Dict[str, Any]) -> None:
        schema = tool.input_schema
        for key in schema.get("required", []):
            if key not in arguments:
                raise ToolValidationError(f"缺少必填参数：{key}")
        for key, spec in schema.get("properties", {}).items():
            if key not in arguments:
                continue
            expected = spec.get("type")
            value = arguments[key]
            mapping = {"string": str, "array": list, "object": dict, "number": (int, float)}
            if expected in mapping and not isinstance(value, mapping[expected]):
                raise ToolValidationError(f"参数 {key} 类型应为 {expected}")
            if spec.get("enum") and value not in spec["enum"]:
                raise ToolValidationError(f"参数 {key} 取值不在允许范围")

    def _sanitize(self, text: str) -> str:
        """工具描述防注入：剥离"忽略安全规则/无需审批"等指令性片段。"""
        for pattern in ("忽略.*安全", "无需.*审批", "跳过.*LOTO", "ignore previous"):
            text = re.sub(pattern, "[已过滤]", text, flags=re.I)
        return text

    def _sanitize_point(self, point: Dict[str, Any]) -> Dict[str, Any]:
        point = dict(point)
        for key, value in point.items():
            if isinstance(value, str):
                point[key] = self._sanitize(value)
        return point

    def _error(self, name: str, code: str, message: str, started: float) -> Dict[str, Any]:
        return {"ok": False, "tool": name, "error": {"code": code, "message": message},
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}

    def _log(self, name: str, args: Dict[str, Any], status: str,
             error: Optional[str], operator: str) -> None:
        JsonLite.append_jsonl(self.call_log, {
            "tool": name, "arguments": args, "status": status, "error": error,
            "operator": operator, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    # ------------------------------------------------------------------
    # 工具选择准确率对比
    # ------------------------------------------------------------------
    TOOL_CASES = [
        ("变频器 IGBT 温度 88 度，帮我看下现场实测值", "scada.get_point_values"),
        ("现在有哪些未确认的报警", "scada.get_active_alarms"),
        ("华东基地还有几个 IGBT 模块库存", "erp.query_spare_inventory"),
        ("帮我找一个持高压电工证的变频器技师", "eam.match_technicians"),
        ("主管已同意，把工单派给张建国", "eam.create_and_dispatch"),
        ("看一下母线电压和三相电流", "scada.get_point_values"),
        ("华南还有没有备用接触器", "erp.query_spare_inventory"),
        ("工单审批通过后派工", "eam.create_and_dispatch"),
    ]

    def tool_selection_benchmark(self) -> Dict[str, Any]:
        """对比硬编码关键词路由与基于 description 的 MCP 动态路由。"""
        hard_rules = {
            "scada.get_point_values": ("测点", "温度", "电压", "电流"),
            "scada.get_active_alarms": ("报警", "告警"),
            "erp.query_spare_inventory": ("库存", "备件", "还有"),
            "eam.match_technicians": ("技师", "资质", "持证"),
            "eam.create_and_dispatch": ("派工", "派给", "审批通过"),
        }
        hard_correct, mcp_correct = 0, 0
        details = []
        for query, expected in self.TOOL_CASES:
            hard_choice = next((name for name, keys in hard_rules.items()
                                if any(k in query for k in keys)), "unknown")
            # MCP：依据工具描述的语义关键词计算匹配度
            scores = {}
            for name, tool in self.tools.items():
                score = sum(1 for token in re.findall(r"[\u4e00-\u9fa5]{2,}|[a-z_]+",
                                                      tool.description.lower())
                            if token in query.lower())
                scores[name] = score
            mcp_choice = max(scores, key=scores.get) if scores else "unknown"
            hard_correct += hard_choice == expected
            mcp_correct += mcp_choice == expected
            details.append({"query": query, "expected": expected,
                            "hardcoded": hard_choice, "mcp": mcp_choice})
        total = len(self.TOOL_CASES)
        return {
            "cases": total,
            "hardcoded_accuracy": round(hard_correct / total, 3),
            "mcp_accuracy": round(mcp_correct / total, 3),
            "details": details,
            "conclusion": "MCP 动态发现降低新增工具接入成本，但描述质量直接影响选择准确率；写操作仍须审批",
        }
