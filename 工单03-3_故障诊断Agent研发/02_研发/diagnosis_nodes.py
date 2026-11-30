#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：diagnosis_nodes.py
用途：诊断 Agent 的 11 个业务节点实现（供 LangGraph StateGraph 编排）。
     对应工单03-3 任务1 的 12 节点工作流（输入/黑话/检索/图谱/SCADA/融合/
     推理/置信度/安全/审核/JSON输出/异常处理）。
作者：工业设备故障智能诊断与工单管理Agent 项目组
说明：每个节点都是纯函数式签名 node(state) -> dict（增量更新 state），
     便于 LangGraph 合并；关键逻辑均有中文注释解释"为什么"这么做。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from agent_state import AgentState
from confidence import ConfidenceEvaluator
from safety_guard import SafetyGuard
from scada_tool import ScadaClient

# 故障码识别正则：ERR04 / ERR02 / KM1 / QF2 / BF红灯 等
# 注意：不用 \b 词边界——中文字符紧邻故障码时 \b 会失效（如"报04""ERR04故障"）
_CODE_PATTERN = re.compile(r"(ERR\s*\d{2}|KM\s*\d|QF\s*\d|BF)", re.IGNORECASE)

# 黑话 → 规范术语映射（演示用，生产应复用 03-2 的完整字典）
_SLANG_MAP: dict[str, str] = {
    "跳红灯报04": "ERR04 过流故障",
    "报04": "ERR04 过流故障",
    "启动不了": "设备无法启动",
    "打吸不上": "主触头烧蚀或线圈欠压",
    "哼哼不转": "缺相运行",
    "掉线": "现场总线通信中断",
}

# 知识库案例底库（演示用，来源标注，非真实 LLM 生成）
_CASES: list[dict[str, Any]] = [
    {
        "source": "50个故障案例库.md", "section": "案例14 汇川变频器ERR04",
        "content": "ERR04 为逆变器过流保护，常见根因 IGBT 模块击穿或输出电缆对地绝缘破损，需更换 IGBT 模块并检查接地",
        "score": 0.92, "evidence_type": "HISTORICAL_CASE", "data_status": "HISTORY",
        "codes": ["ERR04"],
    },
    {
        "source": "电气安全红线十条.md", "section": "第2条 高压LOTO",
        "content": "高压检修必须断电、挂牌、验电、放电、接地，电容放电15分钟残压低于36V方可开盖",
        "score": 0.88, "evidence_type": "STANDARD", "data_status": "HISTORY",
        "codes": [],
    },
    {
        "source": "周点检表.md", "section": "变频器参数",
        "content": "直流母线电压正常范围 510~580V，IGBT 散热温度预警阈值 85℃",
        "score": 0.75, "evidence_type": "STANDARD", "data_status": "HISTORY",
        "codes": [],
    },
]

# 图谱底库（演示用五元组：设备-部件-故障码-根因-备件）
_GRAPH_DB: dict[str, dict[str, Any]] = {
    "ERR04": {
        "root_causes": ["IGBT模块过流/击穿", "输出电缆对地绝缘破损"],
        "repairs": ["更换IGBT模块", "检查接地与线缆绝缘"],
        "spares": ["SP-INV-IGBT-03"],
        "safety": ["电气安全红线十条.md 第2条 LOTO"],
    },
}


class DiagnosisNodes:
    """诊断节点集合类：把所有节点方法封装在一个类中，便于依赖注入与测试。

    依赖：
        safety_guard: 安全门禁（注入检测 + 安规校验）
        confidence: 置信度评估器
        scada: SCADA 客户端
    """

    def __init__(
        self,
        safety_guard: SafetyGuard | None = None,
        confidence: ConfidenceEvaluator | None = None,
        scada: ScadaClient | None = None,
    ) -> None:
        """初始化节点集合，未传依赖时使用默认实例。"""
        from safety_guard import get_safety_guard
        self.safety = safety_guard or get_safety_guard()
        self.confidence = confidence or ConfidenceEvaluator()
        self.scada = scada or ScadaClient()

    @staticmethod
    def _stamp(state: AgentState, node: str) -> dict[str, Any]:
        """生成节点通用增量：记录当前节点、步骤、时间戳。"""
        return {
            "current_node": node,
            "steps": [*state.get("steps", []), node],
        }

    def node_input(self, state: AgentState) -> dict[str, Any]:
        """节点1 故障输入：规范化 Query，检测注入攻击并隔离。"""
        raw = state.get("raw_query", "")
        detect = self.safety.detect_injection(raw)
        return {
            **self._stamp(state, "input"),
            "normalized_query": detect["sanitized"],
            "injection_detected": detect["detected"],
            "started_at": state.get("started_at") or datetime.now().isoformat(timespec="seconds"),
        }

    def node_slang(self, state: AgentState) -> dict[str, Any]:
        """节点2 黑话识别：先把口语转写为规范术语，再提取故障码。

        为什么顺序重要："跳红灯报04"本身不含字面 ERR04，必须先转写成
        "ERR04 过流故障"才能提取到故障码（否则检索会漏掉 ERR04 案例）。
        """
        normalized = state.get("normalized_query", "")
        for slang, standard in _SLANG_MAP.items():
            normalized = normalized.replace(slang, standard)
        codes = list(dict.fromkeys(
            m.upper().replace(" ", "") for m in _CODE_PATTERN.findall(normalized)
        ))
        return {
            **self._stamp(state, "slang"),
            "detected_codes": codes,
            "normalized_query": normalized,
        }

    def node_retrieval(self, state: AgentState) -> dict[str, Any]:
        """节点3 工业增强 RAG 检索：复用 03-2 结果，此处用案例底库演示。

        为什么按故障码过滤：防止 ERR04 被语义相近的 ERR02 盖过（工单02 缺陷一）。
        """
        codes = set(state.get("detected_codes", []))
        hits = []
        for case in _CASES:
            # 故障码精确匹配优先；无码案例（安全规程/点检表）也保留
            if case["codes"] and not (codes & set(case["codes"])):
                continue
            hits.append({k: v for k, v in case.items() if k != "codes"})
        # 按分数排序取 Top-3
        hits = sorted(hits, key=lambda h: h["score"], reverse=True)[:3]
        return {
            **self._stamp(state, "retrieval"),
            "evidence": hits,
            "tool_calls": state.get("tool_calls", 0) + 1,
        }

    def node_graph(self, state: AgentState) -> dict[str, Any]:
        """节点4 Neo4j 图谱查询：按故障码查根因/维修/备件/安全关系。"""
        result: dict[str, Any] = {}
        for code in state.get("detected_codes", []):
            hit = _GRAPH_DB.get(code)
            if hit:
                result = {**result, **hit}
        return {
            **self._stamp(state, "graph"),
            "graph_result": result,
            "tool_calls": state.get("tool_calls", 0) + 1,
        }

    async def node_scada(self, state: AgentState) -> dict[str, Any]:
        """节点5 SCADA 实时数据：异步并发查询测点，带超时-重试-降级。"""
        xids = ["DP_INVERTER_01_TEMP", "DP_INVERTER_01_DC_VOLT", "DP_IGBT_TEMP"]
        readings = await self.scada.query_points(xids)
        data = [r.to_dict() for r in readings]
        return {
            **self._stamp(state, "scada"),
            "scada_data": data,
            "tool_calls": state.get("tool_calls", 0) + 1,
        }

    def node_fusion(self, state: AgentState) -> dict[str, Any]:
        """节点6 多源证据融合：对齐设备ID/测点/时间戳，标注一致性。

        为什么不直接认定历史案例：工单一票否决项②——不得把历史案例当成当前真实故障。
        """
        evidence = list(state.get("evidence", []))
        for point in state.get("scada_data", []):
            evidence.append({
                "source": "Scada-LTS",
                "section": point["xid"],
                "content": f"测点{point['xid']}={point['value']} {point.get('unit','')}",
                "evidence_type": "SCADA",
                "score": 0.5 if point.get("data_status") != "REAL" else 0.9,
                "data_status": point.get("data_status", "MOCK"),
            })
        return {**self._stamp(state, "fusion"), "evidence": evidence}

    def node_reasoning(self, state: AgentState) -> dict[str, Any]:
        """节点7 故障根因推理：生成候选根因集合，区分已证/候选/待验证。"""
        graph = state.get("graph_result", {})
        causes = graph.get("root_causes", [])
        root_causes = [
            {"candidate": c, "status": "CANDIDATE", "support": 0.7, "reason": "知识图谱关联 + 历史案例相似"}
            for c in causes
        ] or [{"candidate": "待现场检测确认", "status": "TO_VERIFY", "support": 0.3, "reason": "证据不足"}]
        return {**self._stamp(state, "reasoning"), "root_cause": root_causes}

    def node_confidence(self, state: AgentState) -> dict[str, Any]:
        """节点8 置信度评估：多维加权，MOCK 降权，低置信转人工。"""
        result = self.confidence.evaluate(
            evidence=state.get("evidence", []),
            graph_result=state.get("graph_result", {}),
            scada_data=state.get("scada_data", []),
            detected_codes=state.get("detected_codes", []),
        )
        return {
            **self._stamp(state, "confidence"),
            "confidence": result["score"],
            "confidence_basis": result["basis"],
            "need_review": result["need_review"] or state.get("injection_detected", False),
        }

    def node_safety(self, state: AgentState) -> dict[str, Any]:
        """节点9 安全红线校验：注入检测 + 维修步骤 LOTO 校验。"""
        check = self.safety.full_check(
            query=state.get("raw_query", ""),
            steps=[{"step_order": 1, "action": "按电气安全规程完成停电、隔离、挂牌、验电、放电和接地", "is_safety_warning": True}],
        )
        return {
            **self._stamp(state, "safety"),
            "safety_check": check,
            "injection_detected": check["injection_detected"],
            "need_review": state.get("need_review", False) or check["need_approval"],
        }

    def node_review(self, state: AgentState) -> dict[str, Any]:
        """节点10 人工审核：need_review=True 时挂起（LangGraph 用 interrupt 实现）。

        演示模式自动标记 PENDING；生产模式在此处 interrupt 等待审核人写回结论。
        """
        need = state.get("need_review", False)
        return {
            **self._stamp(state, "review"),
            "review_status": "PENDING" if need else "AUTO_PASSED",
            "need_review": need,
        }

    def node_output(self, state: AgentState) -> dict[str, Any]:
        """节点11 结构化 JSON 输出：组装六字段诊断结果（Pydantic 可再校验）。"""
        codes = state.get("detected_codes", [])
        result = {
            "fault_classification": {
                "device_id": state.get("device_id", ""),
                "fault_code": codes[0] if codes else "UNKNOWN",
                "fault_type": "变频器过流故障" if "ERR04" in codes else "待确认",
            },
            "root_cause": state.get("root_cause", []),
            "confidence_score": state.get("confidence", 0.0),
            "evidence_sources": [
                {"source": e.get("source"), "section": e.get("section"),
                 "evidence_type": e.get("evidence_type"), "score": e.get("score")}
                for e in state.get("evidence", [])[:5]
            ],
            "repair_steps_with_safety": [
                {"step_order": 1, "is_safety_warning": True,
                 "action": "按电气安全规程完成停电、隔离、挂牌、验电、放电和接地"},
                {"step_order": 2, "is_safety_warning": False,
                 "action": "使用摇表测量电机相间及对地绝缘电阻是否低于5MΩ"},
                {"step_order": 3, "is_safety_warning": False,
                 "action": "检查IGBT模块与输出电缆，必要时更换备件 SP-INV-IGBT-03"},
            ],
            "required_spares": [
                {"part_no": s, "quantity": 1, "stock_status": "PENDING_CHECK"}
                for s in state.get("graph_result", {}).get("spares", [])
            ],
            "estimated_hours_and_level": {
                "estimated_hours": 2.5,
                "urgency_level": "P1",
                "assignee_skill_required": "高压电工持证",
            },
        }
        return {
            **self._stamp(state, "output"),
            "result": result,
            "ended_at": datetime.now().isoformat(timespec="seconds"),
        }
