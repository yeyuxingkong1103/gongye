# -*- coding: utf-8 -*-
"""MCP 工具实现（工单 03-4：ERP / EAM / 工单 / SCADA 四类能力）。

工具清单（≥3，实际 6 个）：
1. ``erp_query_spare_inventory`` —— 备件库存与跨仓信息；
2. ``eam_query_technicians``     —— 在岗技师与资质；
3. ``workorder_create``          —— 由诊断结果建单（幂等，未审批不派工）；
4. ``workorder_get``             —— 工单详情与审计事件；
5. ``scada_get_points``          —— 测点快照（含 Quality 与 data_status）；
6. ``knowledge_stats``           —— 知识库/图谱规模（运维巡检）。

所有外部数据默认 Mock，响应中保留 ``data_status=MOCK``，不得伪装实时值。
"""

from __future__ import annotations

import time
from typing import Any, Dict

from src.core.config import get_settings
from src.mcp.registry import ToolRegistry
from src.tools.eam import EamClient
from src.tools.erp import ErpClient
from src.tools.scada import ScadaClient
from src.workorder.service import WorkOrderService


class ToolBox:
    """工具依赖装配与实现（构造注入，便于单测替换）。"""

    def __init__(self, erp: ErpClient | None = None, eam: EamClient | None = None,
                 scada: ScadaClient | None = None,
                 workorders: WorkOrderService | None = None) -> None:
        self.settings = get_settings()
        self.erp = erp or ErpClient(self.settings.section("erp"))
        self.eam = eam or EamClient(self.settings.section("eam"))
        self.scada = scada or ScadaClient(self.settings.section("scada"))
        self.workorders = workorders or WorkOrderService()

    # ------------------------------------------------------------------
    async def erp_query_spare_inventory(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """查询单个备件库存；ERP 异常时返回 UNKNOWN，不假定有货。"""
        data = await self.erp.query_spare_inventory(args["part_no"],
                                                    args.get("site_id", "East_China"))
        return {"ok": True, "data": data, "queried_at": _now()}

    async def eam_query_technicians(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """查询基地在岗技师，供派工 Agent 做资质过滤。"""
        techs = await self.eam.query_technicians(args["site_id"],
                                                 args.get("skill", ""))
        return {"ok": True, "count": len(techs), "items": techs, "queried_at": _now()}

    async def workorder_create(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """由诊断 JSON 建单；高风险/未审批只停留在待审批，不自动派工。"""
        role = args.get("operator_role", "technician")
        approved_by = args.get("approved_by")
        if approved_by and role not in ("supervisor", "expert", "admin"):
            return {"ok": False, "error": "低权限角色不得审批派工", "role": role}
        return await self.workorders.create(
            diagnosis=args["diagnosis"], device_id=args["device_id"],
            site_id=args.get("site_id", "East_China"), operator=args["operator"],
            approved_by=approved_by)

    def workorder_get(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """查询工单详情与状态流转事件。"""
        record = self.workorders.get(args["workorder_id"])
        if not record:
            return {"ok": False, "error": "工单不存在"}
        return {"ok": True, **record}

    async def scada_get_points(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """读取测点快照：数值、时间戳、Quality Flag 与数据状态。"""
        data = await self.scada.get_points(args.get("xids") or ["DP_INVERTER_01_TEMP"])
        return {"ok": True, **data, "queried_at": _now()}

    def knowledge_stats(self, _args: Dict[str, Any]) -> Dict[str, Any]:
        """知识库与图谱规模（无需参数），用于运维巡检。"""
        import json as _json
        path = self.settings.paths["storage_dir"] / "graph.json"
        data = {"nodes": [], "edges": []}
        if path.exists():
            data = _json.loads(path.read_text(encoding="utf-8"))
        return {"ok": True,
                "graph": {"nodes": len(data.get("nodes", [])),
                          "edges": len(data.get("edges", []))},
                "queried_at": _now()}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def build_registry(toolbox: ToolBox | None = None) -> ToolRegistry:
    """装配 MCP 工具注册表；``tools/list`` 即由此动态生成。"""
    box = toolbox or ToolBox()
    reg = ToolRegistry()
    site = {"type": "string", "description": "基地编码", "default": "East_China"}

    reg.register(
        "erp_query_spare_inventory",
        "查询 ERP 备件本地库存、安全库存、库位与跨仓库存；异常返回 UNKNOWN。",
        {"type": "object", "properties": {"part_no": {"type": "string"},
                                          "site_id": site},
         "required": ["part_no"]})(box.erp_query_spare_inventory)
    reg.register(
        "eam_query_technicians",
        "查询 EAM 中指定基地的在岗技师、证书与负荷，用于资质匹配。",
        {"type": "object", "properties": {"site_id": site,
                                          "skill": {"type": "string"}},
         "required": ["site_id"]})(box.eam_query_technicians)
    reg.register(
        "workorder_create",
        "由六要素诊断结果创建工单（幂等）；未审批不自动派工。",
        {"type": "object",
         "properties": {"diagnosis": {"type": "object"}, "device_id": {"type": "string"},
                        "site_id": site, "operator": {"type": "string"},
                        "operator_role": {"type": "string"},
                        "approved_by": {"type": ["string", "null"]}},
         "required": ["diagnosis", "device_id", "operator"]})(box.workorder_create)
    reg.register(
        "workorder_get", "查询工单详情、状态与审计事件。",
        {"type": "object", "properties": {"workorder_id": {"type": "string"}},
         "required": ["workorder_id"]})(box.workorder_get)
    reg.register(
        "scada_get_points", "读取 SCADA 测点快照，返回数值、时间戳与 Quality Flag。",
        {"type": "object", "properties": {"xids": {"type": "array",
                                                   "items": {"type": "string"}}},
         "required": []})(box.scada_get_points)
    reg.register(
        "knowledge_stats", "查询知识图谱节点/边与索引规模。",
        {"type": "object", "properties": {}, "required": []})(box.knowledge_stats)
    return reg
