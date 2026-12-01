# -*- coding: utf-8 -*-
"""统一工具路由：硬编码 Function Calling vs MCP 动态发现。

- hardcoded：意图 → 固定工具名（人工维护映射），参数用固定正则抽取；
- mcp：读取 MCP tools/list 的 name/description/inputSchema，按语义相似度动态选择，
  并依据 Schema 枚举/格式做参数归一化（别名、编码、数量）。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.rbac import Actor
from ..common.utils import jsonl_read
from .registry import MCPRegistry

HARDCODED_RULES = [
    (("调拨", "扣减"), "erp.commit_transfer"),
    (("状态同步", "状态回写", "回写", "同步为"), "eam.update_workorder_status"),
    (("库存", "备件", "缺件", "仓库"), "erp.query_spare_inventory"),
    (("测点", "SCADA", "scada", "温度", "电流", "振动"), "scada.query_points"),
    (("派工", "派给", "派发", "建单", "创建工单"), "eam.create_and_dispatch"),
    (("知识", "案例", "沉淀", "入库"), "knowledge.publish_case"),
]
SITE_ALIASES = {"华东": "华东", "华南": "华南", "西南": "西南",
                "东区": "华东", "华东基地": "华东", "南区": "华南", "华南基地": "华南",
                "西区": "西南", "西南基地": "西南", "East_China": "华东",
                "South_China": "华南", "Southwest_China": "西南"}
STATUS_WORDS = ("已派工", "维修中", "待审核", "已关闭")
SCENARIO_HINTS = (("过期", "stale"), ("正常", "normal"), ("过温", "err04_overheat"))


class ToolRouter:
    """两套工具选择策略的统一入口，并提供离线对比评测。"""

    def __init__(self, registry: MCPRegistry,
                 cases_path: Optional[Path] = None) -> None:
        self.registry = registry
        self.cases_path = Path(cases_path) if cases_path else CONFIG.GOLDEN_TOOL_CASES

    # ---------------- 选择 ----------------
    def select(self, intent: str, mode: str = "mcp") -> Dict:
        if mode == "hardcoded":
            tool = self._hardcoded_select(intent)
            contract = self.registry.get(tool) if tool else None
            arguments = self._extract(intent, contract, rich=False) if contract else {}
            return {"mode": "hardcoded", "intent": intent, "tool": tool,
                    "arguments": arguments, "discovered_by": "hardcoded_map"}
        ranked = self.registry.discover(intent, top_k=3)
        tool = ranked[0]["name"] if ranked else None
        contract = self.registry.get(tool) if tool else None
        arguments = self._extract(intent, contract, rich=True) if contract else {}
        return {"mode": "mcp", "intent": intent, "tool": tool, "arguments": arguments,
                "candidates": ranked, "discovered_by": "mcp.tools/list+description"}

    def _hardcoded_select(self, intent: str) -> Optional[str]:
        for keywords, tool in HARDCODED_RULES:
            if any(keyword in intent for keyword in keywords):
                return tool
        return None

    def _extract(self, intent: str, contract: Optional[Dict], rich: bool) -> Dict:
        if not contract:
            return {}
        name = contract["name"]
        args: Dict = {}
        part = re.search(r"SP-[A-Z0-9\-]+", intent)
        if part and "part_no" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["part_no"] = part.group(0)
        site = next((v for k, v in SITE_ALIASES.items() if k in intent), None) if rich else \
            next((v for v in ("华东", "华南", "西南") if v in intent), None)
        if site and "site_id" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["site_id"] = site
        qty = re.search(r"(\d+)\s*(个|块|件|台|套)", intent)
        if qty and "quantity" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["quantity"] = int(qty.group(1))
        wo = re.search(r"WO-\d{8}-[A-Z_]+-\d{4}", intent)
        if wo:
            if "workorder_id" in (contract.get("inputSchema") or {}).get("properties", {}):
                args["workorder_id"] = wo.group(0)
        device = re.search(r"EQ-[A-Z0-9\-]+", intent)
        if device and "device_id" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["device_id"] = device.group(0)
        tech = re.search(r"T-\d{4}", intent)
        if tech and "technician_id" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["technician_id"] = tech.group(0)
        draft = re.search(r"TR-\d{8}-[A-Z0-9]+", intent)
        if draft and "draft_id" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["draft_id"] = draft.group(0)
        eam_no = re.search(r"EAM-WO-\d{8}-\d{4}", intent)
        if eam_no and "eam_workorder_no" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["eam_workorder_no"] = eam_no.group(0)
        status = next((s for s in STATUS_WORDS if s in intent), None)
        if status and "status" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["status"] = status
        if rich and "scenario" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["scenario"] = next((v for k, v in SCENARIO_HINTS if k in intent),
                                    "err04_overheat")
        if rich and "action" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["action"] = "deduct_inventory" if "扣减" in intent else "submit_transfer"
        commit = re.search(r"\b[0-9a-f]{7,40}\b", intent)
        if commit and "commit_sha" in (contract.get("inputSchema") or {}).get("properties", {}):
            args["commit_sha"] = commit.group(0)
        return args

    # ---------------- 调用 ----------------
    async def invoke(self, intent: str, mode: str, actor: Actor,
                     approval_token: str = "") -> Dict:
        decision = self.select(intent, mode)
        if not decision.get("tool"):
            return {"ok": False, "decision": decision,
                    "error": {"code": "NO_TOOL_SELECTED", "message": "未匹配到工具"}}
        outcome = await self.registry.call(
            decision["tool"], decision["arguments"], actor,
            approval_token=approval_token, discovered_by=decision["discovered_by"])
        return {"ok": outcome.get("ok", False), "decision": decision, **outcome}

    # ---------------- 评测 ----------------
    def evaluate(self, cases: Optional[List[Dict]] = None,
                 include_cases: bool = True) -> Dict:
        rows = cases if cases is not None else jsonl_read(self.cases_path)
        report = {"total": len(rows), "modes": {}}
        for mode in ("hardcoded", "mcp"):
            selection_ok = params_ok = conditional_ok = 0
            details = []
            for case in rows:
                decision = self.select(case["intent"], mode)
                sel = decision.get("tool") == case["expected_tool"]
                expected = case.get("expected_params") or {}
                pred = decision.get("arguments") or {}
                param = sel and all(pred.get(key) == value for key, value in expected.items())
                selection_ok += int(sel)
                params_ok += int(param)
                conditional_ok += int(bool(param)) if sel else 0
                if include_cases:
                    details.append({"case_id": case.get("case_id"),
                                    "intent": case["intent"],
                                    "expected_tool": case["expected_tool"],
                                    "predicted_tool": decision.get("tool"),
                                    "selection_ok": sel,
                                    "expected_params": expected,
                                    "predicted_params": pred,
                                    "params_ok": bool(param)})
            denom = max(1, len(rows))
            report["modes"][mode] = {
                "tool_selection_accuracy": round(selection_ok / denom, 4),
                "parameter_accuracy": round(params_ok / denom, 4),
                "params_correct_when_selected": round(conditional_ok / max(1, selection_ok), 4),
                "selection_correct": selection_ok,
                "details": details,
            }
        hard, mcp = report["modes"]["hardcoded"], report["modes"]["mcp"]
        report["delta"] = {
            "tool_selection_accuracy": round(mcp["tool_selection_accuracy"]
                                             - hard["tool_selection_accuracy"], 4),
            "parameter_accuracy": round(mcp["parameter_accuracy"]
                                        - hard["parameter_accuracy"], 4),
        }
        return report
