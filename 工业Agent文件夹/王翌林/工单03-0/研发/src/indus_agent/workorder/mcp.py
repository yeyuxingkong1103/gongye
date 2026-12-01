# -*- coding: utf-8 -*-
"""任务6：工具 MCP 化封装与统一路由（Skill 管理）。

每个工具声明 name / description / inputSchema 三要素，并标注权限等级与
requiresApproval。写操作（建单、派工、知识发布）必须携带主管授权；未授权
调用返回结构化错误并写入审计日志，不抛异常堆栈。
"""
from __future__ import annotations

import asyncio
import inspect
import json
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from jsonschema import Draft7Validator

from ..common.config import CONFIG
from ..common.storage import AuditLog, json_write
from ..diagnosis.safety import SafetyRuleEngine


class Tool:
    def __init__(self, name: str, description: str, input_schema: Dict,
                 handler: Callable, requires_approval: bool = False,
                 permission: str = "read") -> None:
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self.handler = handler
        self.requires_approval = requires_approval
        self.permission = permission

    def to_mcp(self) -> Dict:
        return {"name": self.name, "description": self.description,
                "inputSchema": self.input_schema,
                "annotations": {"requiresApproval": self.requires_approval,
                                "permission": self.permission}}


class ToolRouter:
    """统一工具路由（MCP Client 语义）。"""

    def __init__(self, scada=None, erp=None, eam=None, flywheel=None) -> None:
        self.scada = scada
        self.erp = erp
        self.eam = eam
        self.flywheel = flywheel
        self.audit = AuditLog()
        self.safety = SafetyRuleEngine()
        self.tools: Dict[str, Tool] = {}
        self._register_defaults()

    def register(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def _register_defaults(self) -> None:
        self.register(Tool(
            "scada.query_points",
            "查询工业现场 SCADA 实时测点（只读）。参数 xids 为测点 XID 数组；返回数值、单位、质量码与 data_status(REAL/MOCK)。仅用于读取，不得写入。",
            {"type": "object", "required": ["xids"],
             "properties": {"xids": {"type": "array", "items": {"type": "string"}, "minItems": 1}}},
            self._scada_query, permission="read"))
        self.register(Tool(
            "erp.query_inventory",
            "按备件编码与基地查询 ERP 库存（只读）。返回本地库存、安全库存、缺件标记与跨仓库存；ERP 异常时返回 UNKNOWN，禁止假定充足。",
            {"type": "object", "required": ["part_no"],
             "properties": {"part_no": {"type": "string", "pattern": "^SP-[A-Z0-9-]+$"},
                            "site": {"type": "string", "default": "华东"}}},
            self._erp_query, permission="read"))
        self.register(Tool(
            "eam.create_workorder",
            "根据六要素诊断 JSON 创建 EAM 维修工单（写操作）。仅在诊断证据完整、安全校验通过且获得维修主管授权后方可调用；低置信度工单只创建为待复核状态。",
            {"type": "object", "required": ["diagnosis"],
             "properties": {"diagnosis": {"type": "object"}}},
            self._eam_create, requires_approval=True, permission="create_draft"))
        self.register(Tool(
            "eam.approve_dispatch",
            "维修主管确认派工（写操作）。参数含工单号与技师 ID；仅主管/管理员可调用，且技师必须在资质合格推荐名单内。",
            {"type": "object", "required": ["workorder_id", "technician_id"],
             "properties": {"workorder_id": {"type": "string"},
                            "technician_id": {"type": "string"},
                            "supervisor": {"type": "string", "default": "维修主管"}}},
            self._eam_dispatch, requires_approval=True, permission="dispatch"))
        self.register(Tool(
            "knowledge.promote_case",
            "把专家审核通过的维修工单沉淀为新故障案例并增量更新知识库（写操作）。未审核通过的数据禁止入库。",
            {"type": "object", "required": ["workorder_id"],
             "properties": {"workorder_id": {"type": "string"}}},
            self._knowledge_promote, requires_approval=True, permission="publish_knowledge"))

    # ---------------- 处理器 ----------------
    def _scada_query(self, params: Dict, ctx: Dict) -> Dict:
        if self.scada is None:
            return {"ok": False, "error": "SCADA_NOT_CONFIGURED"}
        try:
            return {"ok": True, "result": self.scada.query_points_sync(params["xids"])}
        except RuntimeError:
            return {"ok": True, "result": asyncio.run(self.scada.query_points(params["xids"]))}

    def _erp_query(self, params: Dict, ctx: Dict) -> Dict:
        if self.erp is None:
            return {"ok": False, "error": "ERP_NOT_CONFIGURED"}
        return {"ok": True, "result": self.erp.query(params["part_no"], params.get("site", "华东"))}

    def _eam_create(self, params: Dict, ctx: Dict) -> Dict:
        if self.eam is None:
            return {"ok": False, "error": "EAM_NOT_CONFIGURED"}
        return {"ok": True, "result": self.eam.create_workorder(params["diagnosis"], ctx.get("role", "technician"))}

    def _eam_dispatch(self, params: Dict, ctx: Dict) -> Dict:
        if self.eam is None:
            return {"ok": False, "error": "EAM_NOT_CONFIGURED"}
        return {"ok": True, "result": self.eam.approve_and_assign(
            params["workorder_id"], params.get("supervisor", "维修主管"),
            params["technician_id"], ctx.get("role", "supervisor"))}

    def _knowledge_promote(self, params: Dict, ctx: Dict) -> Dict:
        if self.flywheel is None:
            return {"ok": False, "error": "FLYWHEEL_NOT_CONFIGURED"}
        return {"ok": True, "result": self.flywheel.promote(params["workorder_id"])}

    # ---------------- 调用 ----------------
    def list_tools(self) -> List[Dict]:
        return [t.to_mcp() for t in self.tools.values()]

    def validate_call(self, name: str, params: Dict) -> Dict:
        tool = self.tools.get(name)
        if not tool:
            return {"ok": False, "error_code": "TOOL_NOT_FOUND", "message": f"未知工具 {name}"}
        errors = sorted(Draft7Validator(tool.input_schema).iter_errors(params), key=lambda e: list(e.path))
        if errors:
            return {"ok": False, "error_code": "PARAM_INVALID",
                    "message": "; ".join(f"{'/'.join(map(str, e.path))}: {e.message}" for e in errors)}
        return {"ok": True}

    def call(self, name: str, params: Dict, role: str = "technician",
             approved_by: Optional[str] = None) -> Dict:
        tool = self.tools.get(name)
        if not tool:
            return {"ok": False, "error_code": "TOOL_NOT_FOUND"}
        perm = self.safety.check_permission(role, tool.permission)
        if not perm["allowed"]:
            self.audit.append({"event": "TOOL_UNAUTHORIZED", "tool": name, "role": role})
            return {"ok": False, "error_code": "UNAUTHORIZED", "message": perm["reason"]}
        if tool.requires_approval and not approved_by:
            self.audit.append({"event": "TOOL_APPROVAL_REQUIRED", "tool": name, "role": role})
            return {"ok": False, "error_code": "APPROVAL_REQUIRED",
                    "message": f"{name} 为写操作，必须提供主管审批人"}
        valid = self.validate_call(name, params)
        if not valid["ok"]:
            return valid
        try:
            result = tool.handler(params, {"role": role, "approved_by": approved_by})
        except Exception as exc:
            result = {"ok": False, "error_code": "TOOL_EXEC_ERROR", "message": str(exc)}
        self.audit.append({"event": "TOOL_CALL", "tool": name, "role": role,
                           "approved_by": approved_by, "ok": result.get("ok", False),
                           "params": {k: v for k, v in params.items() if k != "diagnosis"}})
        return result

    # ---------------- 工具选择对比 ----------------
    def tool_selection_eval(self) -> Dict:
        cases = [
            ("查一下变频器当前三相电流和IGBT温度", "scada.query_points"),
            ("读取现场测点 DP_INVERTER_01_TEMP", "scada.query_points"),
            ("看看有没有活跃告警", "scada.query_points"),
            ("查 IGBT 模块在华东仓还有多少库存", "erp.query_inventory"),
            ("备件 SP-INV-IGBT-03 本地缺货吗", "erp.query_inventory"),
            ("华南仓还有多少 IGBT", "erp.query_inventory"),
            ("把诊断结果生成EAM维修工单", "eam.create_workorder"),
            ("创建工单并保存", "eam.create_workorder"),
            ("让主管确认把工单派给周工", "eam.approve_dispatch"),
            ("确认派工给 T-1004", "eam.approve_dispatch"),
            ("维修完成后把这个案例沉淀进知识库", "knowledge.promote_case"),
            ("审核通过后发布新案例", "knowledge.promote_case"),
        ]
        hard_map = {"测点": "scada.query_points", "告警": "scada.query_points",
                    "库存": "erp.query_inventory", "备件": "erp.query_inventory",
                    "创建工单": "eam.create_workorder", "生成EAM": "eam.create_workorder",
                    "派工": "eam.approve_dispatch", "沉淀": "knowledge.promote_case"}
        hard_ok, mcp_ok, rows = 0, 0, []
        for intent, expected in cases:
            hard = next((v for k, v in hard_map.items() if k in intent), None)
            scored = []
            for t in self.tools.values():
                text = t.description + t.name
                score = sum(1 for ch in set(intent) if ch in text)
                scored.append((score, t.name))
            scored.sort(reverse=True)
            mcp = scored[0][1]
            hard_ok += int(hard == expected)
            mcp_ok += int(mcp == expected)
            rows.append({"intent": intent, "expected": expected, "hardcoded": hard, "mcp": mcp,
                         "hardcoded_ok": hard == expected, "mcp_ok": mcp == expected})
        total = len(cases)
        return {"total": total, "hardcoded_accuracy": round(hard_ok / total, 4),
                "mcp_accuracy": round(mcp_ok / total, 4), "details": rows,
                "note": "MCP 动态发现基于工具 description 语义匹配；硬编码基于关键词规则"}
