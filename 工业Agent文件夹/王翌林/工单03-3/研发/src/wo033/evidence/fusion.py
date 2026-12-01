# -*- coding: utf-8 -*-
"""多源证据融合：设备/测点/时间戳对齐、事实分层、冲突分析与候选根因集合。

输出严格区分：
- confirmed_facts：已有证据支持（实时值仅在 REAL 时才算确认；MOCK 标注为观测）；
- candidate_causes：候选根因（历史相似不得直接定论）；
- to_verify：需要现场补充的检测项；
- conflicts：证据间冲突及处理方式。
"""
from __future__ import annotations

import re
from typing import Dict, List

from ..common.utils import truncate


class EvidenceFusion:
    """多源证据融合：设备/测点/时间戳对齐、事实分层、冲突分析与候选根因集合；集中维护该职责的数据与行为。"""
    def __init__(self, device_id: str = "EQ-PORT-CRANE-03") -> None:
        self.device_id = device_id

    # ---------------- 对齐 ----------------
    def align(self, query: str, entities: Dict, graph: Dict, scada: Dict,
              hits: List[Dict]) -> Dict:
        device_in_graph = bool(graph and graph.get("found"))
        scada_applicable = bool(scada and scada.get("applicable"))
        points = scada.get("points", []) if scada_applicable else []
        timestamps = [p.get("timestamp") for p in points if p.get("timestamp")]
        ages = [p.get("age_s") for p in points if p.get("age_s") is not None]
        query_codes = [str(c).upper() for c in (entities.get("fault_codes") or [])]
        alarm_codes = [str(c).upper() for c in (scada.get("cross_check", {}) or {}).get("alarm_codes", [])]
        return {
            "device_id": {"value": self.device_id, "in_graph": device_in_graph,
                          "scada_applicable": scada_applicable},
            "fault_code": {"query": query_codes, "alarm": alarm_codes,
                           "aligned": bool(set(query_codes) & set(alarm_codes)) if query_codes else None},
            "points": [{"xid": p.get("xid"), "name": p.get("name"), "quality": p.get("quality"),
                        "data_status": p.get("data_status"), "age_s": p.get("age_s")}
                       for p in points],
            "timestamp_window": {"min": min(timestamps) if timestamps else None,
                                 "max": max(timestamps) if timestamps else None,
                                 "max_age_s": max(ages) if ages else None},
            "knowledge_sources": [h.get("source") for h in hits[:3]],
            "all_aligned": bool(device_in_graph or scada_applicable),
        }

    # ---------------- 现场支持度 ----------------
    @staticmethod
    def _point(scada: Dict, keyword: str) -> Dict:
        for point in (scada.get("points") or []):
            if keyword in point.get("xid", "") or keyword in point.get("name", ""):
                return point
        return {}

    def _field_support(self, cause: str, scada: Dict) -> Dict:
        if not scada or not scada.get("applicable"):
            return {"level": "none", "note": "设备未接入 SCADA，无法提供现场支持", "points": []}
        if scada.get("data_status") in {"UNAVAILABLE", "HISTORICAL"} or scada.get("degraded"):
            return {"level": "weak", "note": "SCADA 降级/历史快照，现场证据等级降低", "points": []}
        temp = self._point(scada, "TEMP")
        motor_temp = next((p for p in scada.get("points", []) if "MOTOR" in p.get("xid", "")), {})
        currents = [p for p in scada.get("points", []) if p.get("xid", "").endswith("_CURRENT")]
        imbalance = next((c["value"] for c in scada.get("cross_check", {}).get("checks", [])
                          if c.get("check") == "三相电流不平衡度"), None)
        if "IGBT" in cause or "驱动" in cause or "散热" in cause:
            if temp.get("status") == "HIGH":
                return {"level": "strong", "note": f"IGBT散热温度 {temp.get('value')}{temp.get('unit')} 超过阈值 {temp.get('threshold', {}).get('max')}",
                        "points": [temp.get("xid")]}
            return {"level": "conflict", "note": "IGBT 温度未超阈值，不支持该候选",
                    "points": [temp.get("xid")]}
        if "电缆" in cause or "绝缘" in cause:
            if imbalance and imbalance > 10:
                return {"level": "partial", "note": f"三相电流不平衡 {imbalance}% 支持线路/绕组异常，但未测绝缘电阻",
                        "points": [p.get("xid") for p in currents]}
            return {"level": "none", "note": "绝缘电阻/电缆检查未接入 SCADA，需现场测量", "points": []}
        if "绕组" in cause:
            if motor_temp.get("status") == "HIGH" or (imbalance and imbalance > 10):
                return {"level": "partial", "note": "电机温度偏高/三相不平衡，支持绕组异常但需绝缘测试",
                        "points": [motor_temp.get("xid")]}
            return {"level": "none", "note": "需测量绕组绝缘与直流电阻", "points": []}
        if "加速时间" in cause or "负载" in cause:
            freq = self._point(scada, "FREQ")
            return {"level": "partial", "note": "输出频率为 0 且故障发生在加速段，参数需现场核对",
                    "points": [freq.get("xid")]}
        if "制动" in cause:
            return {"level": "none", "note": "制动单元/电阻需现场检测", "points": []}
        return {"level": "none", "note": "该候选无直接现场测点", "points": []}

    # ---------------- 主流程 ----------------
    def fuse(self, query: str, entities: Dict, hits: List[Dict], graph: Dict,
             scada: Dict, memory: List[Dict]) -> Dict:
        causes = self._collect_causes(hits, graph, scada)
        confirmed, to_verify, conflicts = [], [], []
        if graph and graph.get("found"):
            confirmed.append({"fact": f"设备 {self.device_id} 关联故障码 {', '.join(graph.get('faults', []))}",
                              "source": "KNOWLEDGE_GRAPH", "confidence": 0.9})
        alarm_codes = (scada.get("cross_check", {}) or {}).get("alarm_codes", [])
        if alarm_codes:
            status = scada.get("data_status")
            confirmed.append({"fact": f"SCADA 活跃告警：{', '.join(alarm_codes)}（{status}）",
                              "source": "SCADA", "data_status": status,
                              "confidence": 0.85 if status == "REAL" else 0.55})
        for point in (scada.get("points") or []):
            if point.get("status") in {"HIGH", "LOW"} and point.get("value") is not None:
                kind = "REAL" if point.get("data_status") == "REAL" else "MOCK观测"
                confirmed.append({"fact": f"{point['name']} {point['value']}{point['unit']} "
                                          f"（阈值 {point['threshold']}，{kind}）",
                                  "source": "SCADA", "data_status": point.get("data_status"),
                                  "confidence": 0.8 if point.get("data_status") == "REAL" else 0.5})
        confirmed.append({"fact": "维修前必须执行 LOTO 五步与高压放电/验电要求",
                          "source": "SAFETY_RULE", "confidence": 1.0})

        self._conflicts(query, scada, causes, conflicts, memory, graph)
        for cause in causes:
            if cause["field_support"]["level"] in {"none", "conflict"}:
                to_verify.append(f"验证「{cause['candidate'][:40]}」："
                                 f"{cause['field_support']['note']}")
        standard_checks = ["测量输出电缆相间/对地绝缘电阻", "核对加速时间与转矩提升参数",
                           "检查 IGBT 驱动波形与散热硅脂/风扇", "测量电机绕组绝缘与直流电阻"]
        for item in standard_checks:
            if item not in to_verify:
                to_verify.append(item)
        if scada.get("applicable") and scada.get("quality_summary", {}).get("bad", 0):
            to_verify.append("现场复核 Quality=BAD/STALE 的测点并重新采集")
        return {
            "device_id": self.device_id,
            "alignment": self.align(query, entities, graph, scada, hits),
            "confirmed_facts": confirmed,
            "candidate_causes": causes,
            "to_verify": list(dict.fromkeys(to_verify))[:8],
            "conflicts": conflicts,
            "data_provenance": self._provenance(hits, graph, scada, memory),
            "rule": "历史案例相似仅作候选；无现场/图谱双证据不得标记为已确认",
        }

    def _collect_causes(self, hits: List[Dict], graph: Dict, scada: Dict) -> List[Dict]:
        rows: List[Dict] = []
        graph_causes = []
        for facts in (graph.get("facts") or []):
            for cause in facts.get("causes", []):
                graph_causes.append(cause.get("name", ""))
        for name in graph_causes:
            support = self._field_support(name, scada)
            evidence_types = ["KNOWLEDGE_GRAPH"]
            if hits:
                evidence_types.append("HISTORICAL_CASE" if any(
                    "案例" in (h.get("source") or "") for h in hits) else "KNOWLEDGE_BASE")
            status = "待检测确认"
            conf = 0.45 + (0.12 if support["level"] == "strong" else
                           0.07 if support["level"] == "partial" else 0.0)
            if support["level"] == "conflict":
                conf -= 0.1
            if support["level"] == "strong" and scada.get("data_status") == "REAL":
                status = "已确认"
            rows.append({
                "candidate": name, "status": status,
                "support": [f"图谱: {name[:60]}"] + ([support["note"]] if support["note"] else []),
                "confidence": round(max(0.2, min(0.85, conf)), 3),
                "evidence_types": evidence_types,
                "field_support": support,
                "historical_only": False,
            })
        # 检索补充候选（不得覆盖图谱候选，不得定论）
        existing = " ".join(r["candidate"] for r in rows)
        for hit in hits[:3]:
            for sent in re.split(r"[。；\n]", hit.get("text") or ""):
                if any(k in sent for k in ("原因", "导致", "由于", "可能")) and len(sent) > 10:
                    candidate = truncate(sent.strip(), 90)
                    if candidate[:20] in existing:
                        continue
                    rows.append({
                        "candidate": candidate, "status": "待验证",
                        "support": [f"历史/知识相似: {hit.get('source')} {hit.get('section')}"],
                        "confidence": 0.28, "evidence_types": ["HISTORICAL_CASE"],
                        "field_support": {"level": "none", "note": "未验证"},
                        "historical_only": True,
                    })
                    break
        return rows[:6]

    @staticmethod
    def _provenance(hits: List[Dict], graph: Dict, scada: Dict, memory: List[Dict]) -> Dict:
        points = scada.get("points") or []
        return {
            "KNOWLEDGE": len(hits) + (len(graph.get("facts") or []) if graph.get("found") else 0),
            "MEMORY": len(memory), "SCADA_REAL": sum(1 for p in points if p.get("data_status") == "REAL"),
            "SCADA_MOCK": sum(1 for p in points if p.get("data_status") == "MOCK"),
            "SCADA_HISTORICAL": sum(1 for p in points if p.get("data_status") == "HISTORICAL"),
            "note": "KNOWLEDGE/MEMORY 与 MOCK 数据严格区分，MOCK 不作为真实现场结论",
        }

    def _conflicts(self, query: str, scada: Dict, causes: List[Dict],
                   conflicts: List[Dict], memory: List[Dict], graph: Dict) -> None:
        if not scada or not scada.get("applicable"):
            return
        cross = scada.get("cross_check") or {}
        alarm_codes = [str(c).upper() for c in cross.get("alarm_codes", [])]
        if not alarm_codes and re.search(r"(报|跳|故障|停机|启动不了|报警)", query):
            conflicts.append({"type": "ALARM_ABSENT",
                              "description": "用户描述设备故障/报警，但 SCADA 无活跃告警",
                              "sources": ["USER_INPUT", "SCADA"],
                              "resolution": "以现场复测与报警记录核对为准，不因无告警否定故障"})
        if cross.get("consistency") == "CONSISTENT" and not cross.get("violations") and alarm_codes == []:
            conflicts.append({"type": "MEASUREMENT_NORMAL",
                              "description": "SCADA 测点均在阈值内，与报修描述不一致",
                              "sources": ["SCADA", "USER_INPUT"],
                              "resolution": "检查测点映射/时间窗口，安排现场复核"})
        q = scada.get("quality_summary") or {}
        if q.get("bad", 0) or q.get("stale", 0):
            conflicts.append({"type": "DATA_QUALITY",
                              "description": f"存在 Quality BAD/STALE 测点 {q.get('bad', 0) + q.get('stale', 0)} 个",
                              "sources": ["SCADA"], "resolution": "降低现场证据等级并转现场复核"})
        if scada.get("degraded"):
            conflicts.append({"type": "SCADA_DEGRADED",
                              "description": "SCADA 超时重试后降级为历史快照/不可用",
                              "sources": ["SCADA"], "resolution": "证据标记 HISTORICAL，置信度扣分"})
        for cause in causes:
            if cause["field_support"]["level"] == "conflict":
                conflicts.append({"type": "CAUSE_CONTRADICTED",
                                  "description": f"候选「{cause['candidate'][:40]}」与现场测点冲突",
                                  "sources": ["KNOWLEDGE_GRAPH", "SCADA"],
                                  "resolution": "保留为待验证，不提升为已确认"})
        if memory:
            conflicts.append({"type": "MEMORY_REFERENCE",
                              "description": "存在跨会话历史记忆，仅作参考，不作为当前证据",
                              "sources": ["MEMORY"], "resolution": "source_type=MEMORY 与 KNOWLEDGE 分列"})
