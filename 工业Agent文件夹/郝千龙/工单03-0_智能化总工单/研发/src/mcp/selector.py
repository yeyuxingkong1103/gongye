# -*- coding: utf-8 -*-
"""MCP 工具选择器（Tool Selection）。

用途：在多工具场景下，把自然语言请求路由到最合适的 MCP 工具，并给出
可解释的候选排序。算法为"关键词规则 + 字段槽位"打分（零模型调用、可复现），
适合工业现场对确定性和低时延的要求；未命中任何规则时返回
``clarification_required``，避免乱调工具。

对应工单 03-4：MCP Server 工具动态发现与 Tool Selection 报告。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

# 工具 -> (关键词, 说明)；关键词命中越具体分越高
TOOL_KEYWORDS: Dict[str, List[str]] = {
    "erp_query_spare_inventory": ["备件", "库存", "缺货", "调拨", "IGBT", "熔断器",
                                  "接触器", "SP-", "物料"],
    "eam_query_technicians": ["技师", "派工", "人员", "资质", "电工", "谁去", "在岗"],
    "workorder_create": ["建单", "创建工单", "开工单", "报修", "生成工单", "派单"],
    "workorder_get": ["工单状态", "工单详情", "进度", "到哪一步", "WO-"],
    "scada_get_points": ["测点", "温度", "电压", "电流", "频率", "报警", "SCADA", "实时"],
    "knowledge_stats": ["知识库", "图谱", "多少节点", "索引规模", "资产统计"],
}


class ToolSelector:
    """规则 + 槽位打分的工具路由器。"""

    def __init__(self, keywords: Dict[str, List[str]] | None = None) -> None:
        self.keywords = keywords or TOOL_KEYWORDS

    # ------------------------------------------------------------------
    def score(self, query: str, tool: str) -> Dict[str, Any]:
        """计算单工具得分，返回命中的关键词与得分明细。"""
        text = query.upper()
        hits = [kw for kw in self.keywords.get(tool, [])
                if kw.upper() in text]
        # 关键词越长越具体：按长度加权，避免"工单"这种宽泛词压过"工单详情"
        score = sum(2.0 if len(kw) >= 4 else 1.0 for kw in hits)
        # 槽位加分：出现备件号/工单号/测点名等强信号
        if tool == "erp_query_spare_inventory" and re.search(r"SP-[A-Z0-9\-]+", text):
            score += 3.0
        if tool == "workorder_get" and re.search(r"WO-\d{8}-[A-F0-9]{6}", text):
            score += 3.0
        # "建单/生成工单"是强建单信号；"派工"单独出现时可能只是问技师，不额外加分
        if tool == "workorder_create" and re.search(r"建单|创建工单|开工单|生成工单|报修", text):
            score += 3.0
        if tool == "scada_get_points" and re.search(r"DP_[A-Z0-9_]+", text):
            score += 3.0
        return {"tool": tool, "score": round(score, 2), "hits": hits}

    def rank(self, query: str) -> List[Dict[str, Any]]:
        """返回全部工具的得分排序（含 0 分，便于解释为何未选）。"""
        rows = [self.score(query, tool) for tool in self.keywords]
        return sorted(rows, key=lambda r: (-r["score"], r["tool"]))

    def select(self, query: str, min_score: float = 1.0) -> Dict[str, Any]:
        """选择 Top-1 工具；低于阈值则要求澄清。"""
        ranking = self.rank(query)
        top = ranking[0]
        if top["score"] < min_score:
            return {"query": query, "selected": None, "confidence": 0.0,
                    "ranking": ranking[:3],
                    "reason": "未命中任何工具规则，需补充设备/备件/工单号等信息"}
        total = sum(r["score"] for r in ranking) or 1.0
        return {
            "query": query, "selected": top["tool"],
            "confidence": round(top["score"] / total, 4),
            "reason": f"命中关键词 {top['hits']}，得分 {top['score']}",
            "ranking": ranking[:3],
        }


def build_cases() -> List[Dict[str, Any]]:
    """工具选择评测集（12 条，覆盖 6 个工具与 2 条应澄清样本）。"""
    return [
        {"query": "IGBT 模块 SP-INV-IGBT-03 本地还有库存吗", "expected": "erp_query_spare_inventory"},
        {"query": "East_China 基地有哪些变频器维修资质的技师", "expected": "eam_query_technicians"},
        {"query": "按这份诊断结果帮我建单派工", "expected": "workorder_create"},
        {"query": "WO-20261127-A1B2C3 这个工单现在什么状态", "expected": "workorder_get"},
        {"query": "读一下 DP_INVERTER_01_TEMP 当前的温度和报警", "expected": "scada_get_points"},
        {"query": "知识图谱现在有多少节点和边", "expected": "knowledge_stats"},
        {"query": "熔断器 SP-INV-FUSE-01 缺货的话从哪个仓调拨", "expected": "erp_query_spare_inventory"},
        {"query": "主起升这台设备谁去修比较合适，要有高压证", "expected": "eam_query_technicians"},
        {"query": "生成工单，设备号 EQ-PORT-CRANE-03", "expected": "workorder_create"},
        {"query": "上次那张工单进度到哪一步了", "expected": "workorder_get"},
        {"query": "母线电压和 IGBT 温度实时值多少", "expected": "scada_get_points"},
        {"query": "索引规模有多大", "expected": "knowledge_stats"},
        {"query": "今天码头食堂吃什么", "expected": None},
        {"query": "你好，在吗", "expected": None},
    ]
