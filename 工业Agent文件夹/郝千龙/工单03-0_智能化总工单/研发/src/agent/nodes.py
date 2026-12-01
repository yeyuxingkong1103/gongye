# -*- coding: utf-8 -*-
"""诊断 Agent 节点实现（LangGraph 节点函数集合）。

设计原则：
1. 每个节点只做一件事，输入/输出均为 DiagState 的局部更新；
2. 所有证据必须可溯源，禁止编造设备数据；
3. 维修步骤由知识库原文抽取，缺 LOTO 时由安全门禁强制前置；
4. 节点执行统一计入步数，超过 20 步强制转人工。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from src.agent.confidence import ConfidenceEvaluator
from src.agent.reasoning import FaultReasoner
from src.agent.safety import SafetyGate
from src.agent.state import DiagState
from src.tools.scada import ScadaClient


class DiagnosticNodes:
    """节点集合：依赖注入检索器、SCADA、图谱、安全与置信度组件。"""

    def __init__(self, retriever, scada: ScadaClient, graph, safety: SafetyGate,
                 confidence: ConfidenceEvaluator, erp=None, max_steps: int = 20) -> None:
        self.retriever = retriever
        self.scada = scada
        self.graph = graph
        self.safety = safety
        self.confidence = confidence
        self.erp = erp
        self.max_steps = max_steps
        self.reasoner = FaultReasoner(safety)

    # ------------------------------------------------------------------
    @staticmethod
    def _tick(state: DiagState, node: str) -> Dict[str, Any]:
        steps = int(state.get("steps", 0)) + 1
        return {"steps": steps, "current_node": node}

    # ------------------------------------------------------------------
    async def normalize(self, state: DiagState) -> Dict[str, Any]:
        """工业黑话识别与 Query 标准化，记录注入剥离结果。"""
        norm = self.retriever.normalizer.rewrite(state["raw_query"])
        return {
            **self._tick(state, "normalize"),
            "normalized_query": norm["normalized_query"],
            "entities": norm["entities"],
            "injection": {"hits": norm["injection_hits"], "stripped": bool(norm["injection_hits"])},
        }

    # ------------------------------------------------------------------
    async def retrieve(self, state: DiagState) -> Dict[str, Any]:
        """调用混合检索（Dense+BM25+RRF+Reranker）。"""
        result = await self.retriever.retrieve(state["normalized_query"], top_k=5)
        return {
            **self._tick(state, "retrieve"),
            "retrieval": result,
            "tool_calls": int(state.get("tool_calls", 0)) + 1,
        }

    # ------------------------------------------------------------------
    @staticmethod
    def _points_for_query(query: str) -> List[str]:
        if "ERR04" in query.upper() or "变频器" in query:
            return ["DP_INVERTER_01_DC_VOLT", "DP_INVERTER_01_TEMP",
                    "DP_INVERTER_01_OUT_FREQ", "DP_INVERTER_01_CURRENT_U",
                    "DP_INVERTER_01_CURRENT_V", "DP_INVERTER_01_CURRENT_W"]
        return ["DP_MOTOR_TEMP"]

    async def scada_query(self, state: DiagState) -> Dict[str, Any]:
        """并发查询 SCADA 测点与活跃告警，失败自动降级。"""
        xids = self._points_for_query(state["normalized_query"])
        points = await self.scada.get_points(xids)
        alarms = await self.scada.get_active_alarms()
        degraded = list(state.get("degraded", []))
        if points.get("degraded") or not alarms.get("available"):
            degraded.append("SCADA_PARTIAL")
        return {
            **self._tick(state, "scada_query"),
            "scada": {**points, "alarms": alarms},
            "tool_calls": int(state.get("tool_calls", 0)) + 1,
            "degraded": degraded,
        }

    # ------------------------------------------------------------------
    async def graph_query(self, state: DiagState) -> Dict[str, Any]:
        """查询 Neo4j 等价图谱（根因/措施/备件/安全规程）。"""
        codes = state.get("entities", {}).get("fault_codes", [])
        sub = self.graph.query(fault_code=codes[0] if codes else None,
                               device=state.get("device_id"))
        return {**self._tick(state, "graph_query"), "graph": sub}

    # ------------------------------------------------------------------
    async def fuse(self, state: DiagState) -> Dict[str, Any]:
        """多源证据融合：历史知识 + 图谱 + 实时数据，输出事实/候选/待验证项。"""
        evidence: List[Dict[str, Any]] = []
        for item in state.get("retrieval", {}).get("results", [])[:3]:
            evidence.append({
                "source": item["source"], "section": item.get("section", ""),
                "evidence_type": "HISTORICAL_CASE",
                "match_rate": round(float(item.get("score") or 0), 3),
                "data_status": item.get("metadata", {}).get("data_status", "REAL"),
            })
        for path in state.get("graph", {}).get("paths", [])[:5]:
            evidence.append({"source": "Neo4j(等价内存图)", "section": path,
                             "evidence_type": "GRAPH", "data_status": "REAL"})

        facts: List[str] = []
        points = state.get("scada", {}).get("points", {})
        for xid, p in points.items():
            if not p.get("available") or p.get("value") is None:
                continue
            thr = p.get("threshold")
            if thr and (p["value"] < thr[0] or p["value"] > thr[1]):
                facts.append(f"{xid}={p['value']}{p.get('unit','')} 超出标准范围 {thr[0]}~{thr[1]}"
                             f"（数据状态 {p.get('data_status')}）")
                evidence.append({
                    "source": "Scada-LTS", "metric": xid, "value": p["value"],
                    "unit": p.get("unit"), "quality": p.get("quality"),
                    "data_status": p.get("data_status"), "evidence_type": "SCADA",
                })
        for alarm in state.get("scada", {}).get("alarms", {}).get("alarms", []):
            facts.append(f"活跃告警 {alarm['code']}：{alarm['message']}（{alarm['level']}）")

        # 候选根因：优先取图谱根因节点，其次取知识库"根本原因"段落
        candidates: List[Dict[str, str]] = []
        for node in state.get("graph", {}).get("nodes", []):
            if node["label"] == "RootCause":
                candidates.append({"candidate": node["name"], "status": "待检测确认"})
        if not candidates and state.get("retrieval", {}).get("results"):
            text = state["retrieval"]["results"][0].get("text", "")
            section = re.search(r"\*\*根本原因\*\*[：:]\s*(.*?)(?=\n-\s*\*\*|\Z)", text, re.S)
            if section:
                for line in re.split(r"[\n；;]", section.group(1)):
                    line = re.sub(r"^[\-\d\.\s①-⑩]+", "", line).strip()
                    if len(line) > 6:
                        candidates.append({"candidate": line, "status": "待检测确认"})

        pending = ["停电后使用万用表/兆欧表实测 IGBT 与电机电缆绝缘"]
        if state.get("scada", {}).get("degraded"):
            pending.append("SCADA 数据不可用，需现场抄录母线电压与温度")

        return {
            **self._tick(state, "fuse"),
            "evidence": evidence, "facts": facts,
            "candidates": candidates[:5], "pending_checks": pending,
        }

    # ------------------------------------------------------------------
    async def reason(self, state: DiagState) -> Dict[str, Any]:
        """故障推理：调用 FaultReasoner 生成分类、步骤、备件与工时。"""
        return {**self._tick(state, "reason"), **self.reasoner.build(state)}

    # ------------------------------------------------------------------
    async def spare_query(self, state: DiagState) -> Dict[str, Any]:
        """ERP 备件库存核验（工具调用，异常不得假定有货）。"""
        spares = state.get("spares", [])
        if not spares or self.erp is None:
            return {**self._tick(state, "spare_query"), "spares": spares}
        inventory = await self.erp.query_many(
            [{"part_no": s["part_no"], "quantity": s.get("quantity", 1)} for s in spares],
            state.get("site_id", "East_China"))
        by_no = {x["part_no"]: x for x in inventory["items"]}
        evidence = list(state.get("evidence", []))
        enriched = []
        for spare in spares:
            item = by_no.get(spare["part_no"], {})
            enriched.append({
                **spare,
                "part_name": item.get("name") or spare.get("part_name"),
                "local_stock": item.get("local_stock"),
                "safety_stock": item.get("safety_stock"),
                "bin_location": item.get("bin_location"),
                "is_shortage": item.get("is_shortage"),
                "stock_status": item.get("stock_status", "UNKNOWN"),
                "cross_warehouse": item.get("cross_warehouse", []),
                "data_status": item.get("stock_data_status", "UNAVAILABLE"),
            })
            evidence.append({
                "source": "ERP", "evidence_type": "INVENTORY", "metric": spare["part_no"],
                "value": item.get("local_stock"), "unit": "件",
                "quality": item.get("stock_status"), "data_status": item.get("stock_data_status"),
            })
        degraded = list(state.get("degraded", []))
        if not inventory.get("allow_auto_dispatch", False):
            degraded.append("ERP_STOCK_UNKNOWN")
        return {
            **self._tick(state, "spare_query"),
            "spares": enriched, "inventory": inventory, "evidence": evidence,
            "tool_calls": int(state.get("tool_calls", 0)) + 1,
            "degraded": degraded,
        }

    # ------------------------------------------------------------------
    def safety_check(self, state: DiagState) -> Dict[str, Any]:
        """安全红线校验；不合规时自动重构（最多 1 次），仍失败转人工。"""
        context = state["normalized_query"] + " ".join(
            r.get("text", "")[:200] for r in state.get("retrieval", {}).get("results", [])[:1])
        steps = state.get("repair_steps", [])
        check = self.safety.validate_steps(steps, context)
        if not check["passed"]:
            rebuilt = [self.safety.standard_loto_step()] + [
                s for s in steps if s.get("step_order", 0) > 1
            ]
            for i, s in enumerate(rebuilt, start=1):
                s["step_order"] = i
            recheck = self.safety.validate_steps(rebuilt, context)
            if recheck["passed"]:
                steps = rebuilt
                check = recheck
                check["regenerated"] = True
        return {
            **self._tick(state, "safety_check"),
            "repair_steps": steps, "safety": check,
            "evidence": list(state.get("evidence", [])) + [{
                "source": "制度文件/电气安全红线十条.md",
                "section": "LOTO 与安全红线",
                "evidence_type": "SAFETY",
                "data_status": "REAL",
            }],
        }

    # ------------------------------------------------------------------
    def evaluate_confidence(self, state: DiagState) -> Dict[str, Any]:
        """置信度评估与人工审核路由。"""
        score, detail = self.confidence.evaluate(
            state.get("retrieval", {}), state.get("graph", {}), state.get("scada", {}),
            state.get("safety", {}), state.get("evidence", []), state.get("candidates", []))
        need_review = score < self.confidence.threshold or not state.get("safety", {}).get("passed")
        reason = ""
        if score < self.confidence.threshold:
            reason = f"置信度 {score} 低于阈值 {self.confidence.threshold}"
        if not state.get("safety", {}).get("passed"):
            reason = (reason + "；" if reason else "") + "安全红线校验未通过"
        return {
            **self._tick(state, "confidence"),
            "confidence": score, "confidence_detail": detail,
            "need_human_review": need_review, "review_reason": reason,
        }

    # ------------------------------------------------------------------
    def human_review(self, state: DiagState) -> Dict[str, Any]:
        """人工审核节点：显式中断，等待审核人处理（状态可持久化恢复）。"""
        return {
            **self._tick(state, "human_review"),
            "human_review": {"status": "WAITING_HUMAN", "reviewer": None,
                             "reason": state.get("review_reason", "")},
        }

    # ------------------------------------------------------------------
    def output(self, state: DiagState) -> Dict[str, Any]:
        """组装六要素结构化 JSON。"""
        result = {
            "fault_classification": state.get("fault_classification", {}),
            "confidence_score": state.get("confidence", 0.0),
            "evidence_sources": state.get("evidence", []),
            "repair_steps_with_safety": state.get("repair_steps", []),
            "required_spares": state.get("spares", []),
            "estimated_hours_and_level": state.get("estimated", {}),
            "confidence_detail": state.get("confidence_detail", {}),
            "safety_check": state.get("safety", {}),
            "need_human_review": state.get("need_human_review", False),
            "review_reason": state.get("review_reason", ""),
            "trace_id": state.get("trace_id", ""),
            "generator_backend": "rule_based",
            "facts": state.get("facts", []),
            "pending_checks": state.get("pending_checks", []),
            "injection": state.get("injection", {}),
            "human_review": state.get("human_review", {}),
            "degraded": state.get("degraded", []),
        }
        return {**self._tick(state, "output"), "output": result}
