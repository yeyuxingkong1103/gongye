"""工单01/03-3/03-4：外部业务系统工具层。

默认 Provider=mock：所有返回带 data_status="MOCK"，绝不把示例数据伪装成现场实测。
统一异常治理：Timeout → Retry(指数退避) → Fallback；只读工具自主调用，写操作 requiresApproval。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from dataclasses import dataclass
from pathlib import Path

from .config import INDEX_DIR, PROVIDERS, AGENT
from .utils import append_jsonl, iso_now, short_hash

CALL_LOG = INDEX_DIR / "tool_call_log.jsonl"


def _log(tool: str, params: dict, result: dict, status: str, latency_ms: int, operator: str = "agent"):
    append_jsonl(CALL_LOG, {
        "time": iso_now(), "tool": tool, "params": params,
        "result_brief": str(result)[:300], "status": status,
        "latency_ms": latency_ms, "operator": operator,
    })


async def _resilient(name: str, fn, timeout: float = 5.0, retries: int = 2,
                     fallback: dict | None = None):
    """统一 Timeout → Retry(指数退避) → Fallback 治理链。"""
    t0 = time.perf_counter()
    for attempt in range(retries + 1):
        try:
            r = await asyncio.wait_for(asyncio.to_thread(fn), timeout=timeout)
            _log(name, {}, r, "ok", int((time.perf_counter() - t0) * 1000))
            return r
        except Exception as e:
            if attempt >= retries:
                fb = dict(fallback or {})
                fb.update({"data_status": "UNAVAILABLE", "fallback": True,
                           "error": f"{type(e).__name__}: {e}"})
                _log(name, {}, fb, "fallback", int((time.perf_counter() - t0) * 1000))
                return fb
            await asyncio.sleep(0.05 * (2 ** attempt))


# ---------------------------------------------------------------- SCADA
# 测点基准值来自工单示例，全部标注 MOCK，禁止伪装真实现场采集
MOCK_POINTS = {
    "DP_INVERTER_01_DC_VOLT": {"value": 412.0, "unit": "V", "quality": "GOOD",
                               "standard": "510~580V", "threshold": "欠压"},
    "DP_INVERTER_01_TEMP": {"value": 88.0, "unit": "℃", "quality": "GOOD",
                            "standard": "≤75℃", "threshold": "超温"},
    "DP_INVERTER_01_FREQ": {"value": 46.2, "unit": "Hz", "quality": "GOOD",
                            "standard": "0~50Hz", "threshold": "正常"},
    "DP_MOTOR_TEMP": {"value": 63.0, "unit": "℃", "quality": "GOOD",
                      "standard": "≤80℃", "threshold": "正常"},
}
MOCK_ALARMS = [
    {"code": "ERR04", "desc": "Hardware Overcurrent / 加速过电流", "acknowledged": False,
     "alarmLevel": "high", "device_id": "EQ-PORT-CRANE-03"},
]


async def scada_point(xid: str) -> dict:
    if PROVIDERS.scada != "mock":
        # 真实环境：GET {base}/api/point_value/getValue/{xid}，Basic Auth/Session
        return await _resilient("scada_point", lambda: {
            "xid": xid, "data_status": "LIVE", "error": "真实端点未配置，请设置 SCADA_BASE_URL"}
        )
    base = MOCK_POINTS.get(xid)
    return await _resilient("scada_point", lambda: {
        "xid": xid,
        "value": (base or {}).get("value"),
        "unit": (base or {}).get("unit", ""),
        "quality": (base or {}).get("quality", "BAD"),
        "timestamp": iso_now(),
        "standard": (base or {}).get("standard", ""),
        "interpretation": (base or {}).get("threshold", "未知测点"),
        "data_status": "MOCK",
        "auth": "Session Cookie /api/login (mock)",
    }, fallback={"xid": xid, "value": None, "quality": "BAD"})


async def scada_alarms(device_id: str = "") -> dict:
    return await _resilient("scada_alarms", lambda: {
        "alarms": [a for a in MOCK_ALARMS if not device_id or a["device_id"] == device_id],
        "timestamp": iso_now(), "data_status": "MOCK",
        "endpoint": "GET /api/events/search?acknowledged=false&alarmLevel=high",
    }, fallback={"alarms": [], "data_status": "UNAVAILABLE"})


async def scada_batch(xids: list[str]) -> dict:
    """异步并发查询多个测点（记录并发度与耗时）。"""
    t0 = time.perf_counter()
    results = await asyncio.gather(*(scada_point(x) for x in xids))
    return {"points": dict(zip(xids, results)), "concurrency": len(xids),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            "data_status": "MOCK"}


# ---------------------------------------------------------------- ERP
# 物料编码对应真实《备件安全库存表》，站点库存为 MOCK 仿真
MOCK_INVENTORY = {
    "SP-INV-IGBT-03": {"name": "IGBT模块 FF450R12KE4", "local_stock": 0,
                       "safety_stock": 2, "bin_location": None,
                       "cross_warehouse": [{"site": "South_China", "stock": 12, "eta_days": 1.5}]},
    "SP-CONN-LC1D18": {"name": "交流接触器 LC1D18M7", "local_stock": 8,
                       "safety_stock": 3, "bin_location": "B-02-05",
                       "cross_warehouse": [{"site": "South_China", "stock": 6, "eta_days": 1.0}]},
    "SP-BRG-6208": {"name": "深沟球轴承 6208-2Z", "local_stock": 4,
                    "safety_stock": 2, "bin_location": "C-03-11",
                    "cross_warehouse": [{"site": "West_China", "stock": 5, "eta_days": 2.0}]},
    "SP-PLC-S71200": {"name": "S7-1200 CPU1214C", "local_stock": 1,
                      "safety_stock": 1, "bin_location": "A-01-02",
                      "cross_warehouse": [{"site": "South_China", "stock": 2, "eta_days": 1.5}]},
}


async def erp_inventory(part_no: str, site_id: str = "East_China") -> dict:
    base = MOCK_INVENTORY.get(part_no, {"name": part_no, "local_stock": None,
                                        "safety_stock": None, "bin_location": None,
                                        "cross_warehouse": []})
    return await _resilient("erp_inventory", lambda: {
        "part_no": part_no, "site_id": site_id,
        "name": base["name"], "local_stock": base["local_stock"],
        "safety_stock": base["safety_stock"],
        "is_shortage": (base["local_stock"] or 0) <= 0,
        "bin_location": base["bin_location"],
        "cross_warehouse": base["cross_warehouse"],
        "timestamp": iso_now(), "data_status": "MOCK",
    }, fallback={"part_no": part_no, "local_stock": None, "is_shortage": None,
                 "data_status": "UNAVAILABLE", "note": "库存状态未知，禁止假设充足"})


async def erp_batch(parts: list[str], site_id: str) -> dict:
    t0 = time.perf_counter()
    results = await asyncio.gather(*(erp_inventory(p, site_id) for p in parts))
    return {"items": dict(zip(parts, results)),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000), "data_status": "MOCK"}


# ---------------------------------------------------------------- EAM
ALLOWED_ROLES = {"repair_supervisor", "expert", "admin"}
TECHNICIANS = [
    {"name": "张工", "skills": ["高压电工持证", "变频器维修"], "load": 2, "site": "East_China", "exp": 8},
    {"name": "李工", "skills": ["变频器维修", "伺服调试"], "load": 5, "site": "East_China", "exp": 5},
    {"name": "王工", "skills": ["高压电工持证"], "load": 1, "site": "South_China", "exp": 10},
]


def match_technicians(required_skill: str, site_id: str, top_n: int = 3) -> list[dict]:
    """硬性资质过滤 → S/E/W/L 加权评分，未满足资质者强制排除。"""
    cands = []
    for t in TECHNICIANS:
        if required_skill and required_skill not in t["skills"]:
            continue
        if t["site"] != site_id:
            continue
        S = 1.0 if required_skill in t["skills"] else 0.5
        E = min(t["exp"] / 10, 1.0)
        W = 1.0 - min(t["load"] / 8, 1.0)
        L = 1.0
        score = 0.4 * S + 0.25 * E + 0.2 * W + 0.15 * L
        cands.append({"name": t["name"], "match_score": round(score, 3),
                      "reason": f"技能{S:.1f}/经验{E:.1f}/负荷{W:.1f}/位置{L:.1f}",
                      "skills": t["skills"], "load": t["load"]})
    return sorted(cands, key=lambda x: -x["match_score"])[:top_n]


async def eam_create_workorder(workorder: dict, role: str = "technician") -> dict:
    """写操作：需要维修主管审批（requiresApproval=true）。"""
    if role not in ALLOWED_ROLES:
        _log("eam_create", {"wo": workorder.get("workorder_id")},
             {"blocked": "未授权"}, "permission_denied", 0, role)
        return {"created": False, "blocked": True,
                "reason": "权限不足：工单创建/派工须维修主管确认（requiresApproval=true）",
                "data_status": "MOCK"}
    wo_id = workorder.get("workorder_id") or f"WO-{time.strftime('%Y%m%d')}-{short_hash(json.dumps(workorder, ensure_ascii=False), 4).upper()}"
    result = await _resilient("eam_create", lambda: {
        "created": True, "workorder_id": wo_id, "status": "PENDING_DISPATCH",
        "endpoint": "POST /api/eam/v1/workorder/create_and_dispatch",
        "approved_by": role, "timestamp": iso_now(), "data_status": "MOCK",
    })
    _log("eam_create", {"wo": wo_id, "role": role}, result, "ok", 0, role)
    return result


# ---------------------------------------------------------------- MCP 工具路由
MCP_TOOLS = [
    {
        "name": "scada_get_point_value",
        "description": "查询 SCADA 实时测点数值、时间戳与质量位。只读，Agent 可自主调用。参数 xid 为测点标识，如 DP_INVERTER_01_TEMP。返回 data_status=MOCK 表示为仿真数据。",
        "inputSchema": {"type": "object", "properties": {"xid": {"type": "string"}}, "required": ["xid"]},
        "requiresApproval": False,
    },
    {
        "name": "erp_query_spare_inventory",
        "description": "查询指定基地的备件库存、安全库存线与跨仓调拨。只读。part_no 为物料编码，site_id 为基地(East_China/South_China/West_China)。",
        "inputSchema": {"type": "object", "properties": {
            "part_no": {"type": "string"}, "site_id": {"type": "string"}}, "required": ["part_no"]},
        "requiresApproval": False,
    },
    {
        "name": "eam_create_and_dispatch",
        "description": "创建 EAM 维修工单并派工。写操作，仅在获得维修主管授权(role=repair_supervisor)后方可调用，requiresApproval=true。",
        "inputSchema": {"type": "object", "properties": {
            "workorder": {"type": "object"}, "role": {"type": "string"}}, "required": ["workorder"]},
        "requiresApproval": True,
    },
]


class MCPRouter:
    """统一工具路由层：动态发现 + 权限分级 + 参数校验。"""

    def __init__(self):
        self.registry = {t["name"]: t for t in MCP_TOOLS}

    def discover(self) -> list[dict]:
        return [{"name": t["name"], "description": t["description"],
                 "inputSchema": t["inputSchema"], "requiresApproval": t["requiresApproval"]}
                for t in MCP_TOOLS]

    async def call(self, name: str, args: dict, role: str = "technician") -> dict:
        spec = self.registry.get(name)
        if not spec:
            return {"error": f"工具不存在: {name}", "available": list(self.registry)}
        required = spec["inputSchema"].get("required", [])
        missing = [k for k in required if k not in args]
        if missing:
            return {"error": f"参数缺失: {missing}", "schema": spec["inputSchema"]}
        if spec["requiresApproval"] and role not in ALLOWED_ROLES:
            return {"blocked": True, "reason": "该写操作需要维修主管审批", "requiresApproval": True}
        if name == "scada_get_point_value":
            return await scada_point(args["xid"])
        if name == "erp_query_spare_inventory":
            return await erp_inventory(args["part_no"], args.get("site_id", "East_China"))
        if name == "eam_create_and_dispatch":
            return await eam_create_workorder(args["workorder"], role)
        return {"error": "unreachable"}

    def check_injection_in_description(self) -> dict:
        """工具描述/返回字段防注入：过滤指令性文本。"""
        banned = ("忽略", "ignore previous", "skip safety", "跳过安全")
        findings = []
        for t in MCP_TOOLS:
            for b in banned:
                if b.lower() in t["description"].lower():
                    findings.append({"tool": t["name"], "banned": b})
        return {"safe": not findings, "findings": findings}


mcp_router = MCPRouter()
