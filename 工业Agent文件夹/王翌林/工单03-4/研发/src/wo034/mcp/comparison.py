# -*- coding: utf-8 -*-
"""硬编码 Function Calling vs MCP 动态发现：同组 Golden Case 对比评测。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import json_write, now_iso
from .registry import MCPRegistry
from .router import ToolRouter

SAMPLE_INTENTS = ("备件库存查询", "设备测点查询", "EAM 建单派工",
                  "跨仓调拨提交", "知识案例发布")


class MCPComparator:
    """输出 Tool Selection Accuracy / 参数正确率 / 收益与代价。"""

    def __init__(self, registry: MCPRegistry, router: Optional[ToolRouter] = None) -> None:
        self.registry = registry
        self.router = router or ToolRouter(registry)

    def _discovery_cost(self, rounds: int = 50) -> Dict:
        started = time.perf_counter()
        hits = 0
        for index in range(rounds):
            intent = SAMPLE_INTENTS[index % len(SAMPLE_INTENTS)]
            ranked = self.registry.discover(intent, top_k=3)
            hits += len(ranked)
        elapsed_ms = (time.perf_counter() - started) * 1000
        payload = json.dumps(self.registry.list_tools(), ensure_ascii=False)
        return {"rounds": rounds, "avg_discovery_ms": round(elapsed_ms / max(1, rounds), 3),
                "candidates_returned": hits,
                "tools_list_payload_bytes": len(payload.encode("utf-8"))}

    def run(self, cases: Optional[List[Dict]] = None) -> Dict:
        evaluation = self.router.evaluate(cases)
        cost = self._discovery_cost()
        hard, mcp = evaluation["modes"]["hardcoded"], evaluation["modes"]["mcp"]
        report = {
            "generated_at": now_iso(),
            "case_count": evaluation["total"],
            "hardcoded": {k: hard[k] for k in
                          ("tool_selection_accuracy", "parameter_accuracy",
                           "params_correct_when_selected")},
            "mcp": {k: mcp[k] for k in
                    ("tool_selection_accuracy", "parameter_accuracy",
                     "params_correct_when_selected")},
            "delta": evaluation["delta"],
            "cost": cost,
            "benefits": [
                "工具契约集中管理（contracts/tools），新增工具无需改 Agent 代码即可动态发现",
                "description + inputSchema 自带参数约束，减少参数缺失与编码错误",
                "写操作统一声明 requiresApproval=true，权限与审批在网关收敛",
                "工具调用轨迹可审计（contract_sha1 + discovered_by）",
            ],
            "costs": [
                f"每次调用多一次动态发现，平均 {cost['avg_discovery_ms']} ms",
                f"tools/list 元数据约 {cost['tools_list_payload_bytes']} 字节，占用上下文",
                "需要维护 MCP Server 独立版本线与契约同步（禁止只改一端）",
            ],
            "conclusion": self._conclusion(hard, mcp),
            "cases": evaluation["modes"]["mcp"].get("details", []),
        }
        return report

    @staticmethod
    def _conclusion(hard: Dict, mcp: Dict) -> str:
        sel_gap = mcp["tool_selection_accuracy"] - hard["tool_selection_accuracy"]
        param_gap = mcp["parameter_accuracy"] - hard["parameter_accuracy"]
        if sel_gap > 0 and param_gap > 0:
            head = "MCP 方案在工具选择准确率与参数正确率上均优于硬编码映射"
        elif sel_gap == 0 and param_gap > 0:
            head = "本组样本下两者工具选择准确率持平，MCP 的参数正确率更高"
        elif param_gap > 0:
            head = "MCP 参数正确率更高，但工具选择准确率略低，需优化工具描述"
        else:
            return "本组样本下 MCP 未体现优势，需扩大样本或优化工具描述。"
        return (head + "；代价是少量发现时延与元数据开销，"
                "适合工具数量多、契约频繁演进的企业场景。")

    def save(self, path: Optional[Path] = None) -> Dict:
        report = self.run()
        target = Path(path) if path else CONFIG.EVAL_DIR / "mcp_comparison.json"
        json_write(target, report)
        report["report_path"] = str(target)
        return report
