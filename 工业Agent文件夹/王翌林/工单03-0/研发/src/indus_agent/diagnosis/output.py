# -*- coding: utf-8 -*-
"""任务5：六要素结构化输出装配与 Schema 校验。"""
from __future__ import annotations

from typing import Dict, List

from ..common.config import CONFIG
from ..common.schema import validate


class DiagnosisOutputAssembler:
    """诊断输出装配器：统一组织知识、图谱和实时测点证据，并验证六要素契约。"""

    @staticmethod
    def assemble_payload(state: Dict, doc_paths: Dict[str, str]) -> Dict:
        """把一次诊断状态装配为六要素 JSON，并做 Schema 校验。"""
        facts = state["graph"]
        scada_points = state["scada"]["points"]["points"]
        key_points = [p for p in scada_points if any(k in p["xid"] for k in
                      ("CURRENT_U", "DC_VOLT", "INVERTER_01_TEMP", "FREQ"))]
        evidence: List[Dict] = []
        for h in state["evidence"][:3]:
            evidence.append({
                "source": doc_paths.get(h.get("doc_id"), h.get("doc_id") or "知识库"),
                "section": h.get("section"),
                "evidence_type": "HISTORICAL_CASE" if str(h.get("section", "")).startswith("案例") else "KNOWLEDGE",
                "data_status": "KNOWLEDGE", "chunk_id": h.get("chunk_id"),
                "snippet": (h.get("text") or "")[:180],
                "match_rate": round(min(1.0, float(h.get("score") or 0) / 3.5), 3),
            })
        if facts.get("found"):
            evidence.append({
                "source": "Neo4j知识图谱", "section": f"故障码 {state.get('fault_code')}",
                "evidence_type": "GRAPH", "data_status": "KNOWLEDGE",
                "snippet": "；".join("→".join(path) for path in facts.get("paths", [])[:3]),
            })
        for p in key_points:
            evidence.append({
                "source": "Scada-LTS", "metric": p["xid"], "value": p["value"],
                "unit": p.get("unit", ""), "quality": p["quality"],
                "data_status": p["data_status"], "timestamp": p["timestamp"],
                "evidence_type": "SCADA",
            })
        evidence.append({"source": "电气安全红线十条.md", "section": "LOTO 第3条",
                         "evidence_type": "MANUAL", "data_status": "KNOWLEDGE",
                         "snippet": "停电→验电→放电→挂接地线→挂牌上锁"})
        spares = []
        for s in state.get("spares_candidates", [])[:3]:
            spares.append({"part_no": s["part_no"], "part_name": s.get("name") or "待ERP校验",
                           "quantity": 1, "stock_status": "PENDING_CHECK", "source": "GRAPH"})
        # 安全系统判定，用于技能要求（避免 engine 与 output 循环依赖）
        assignee = ("高压电工持证 + 变频器维修经验"
                    if str(state.get("fault_code", "")).upper().startswith(("ERR", "OC"))
                    else "低压电工持证")
        payload = {
            "workorder_no": "",
            "trace_id": state["session_id"],
            "session_id": state["session_id"],
            "data_status": "MOCK" if state["scada"]["points"]["data_status"] == "MOCK" else "REAL",
            "fault_classification": {
                "device_id": state["device_id"], "device_name": "港口3#门式起重机主起升机构",
                "site_id": "华东", "system": state.get("system", "变频/驱动"),
                "fault_type": state.get("fault_type", "待确认"),
                "fault_code": state.get("fault_code", ""),
                "root_cause": "；".join(c["candidate"] for c in state["candidates"][:2]),
                "root_cause_candidates": state["candidates"],
                "location": "主起升变频器柜",
            },
            "confidence_score": state["confidence"],
            "confidence_basis": state["confidence_detail"]["components"] | {
                "penalty": state["confidence_detail"]["penalty"],
                "formula": state["confidence_detail"]["formula"]},
            "evidence_sources": evidence,
            "repair_steps_with_safety": state["repair_steps"],
            "required_spares": spares,
            "estimated_hours_and_level": {
                "estimated_hours": 2.5 if state.get("fault_code") else 2.0,
                "urgency_level": "P1", "assignee_skill_required": assignee,
                "downtime_cost_per_hour": 12000,
            },
            "dispatch": {
                "strategy": state["confidence_detail"]["strategy"],
                "status": "REVIEW" if state["confidence_detail"]["strategy"] == "manual_review" else "PENDING_APPROVAL",
                "rule": f"confidence>={CONFIG.CONFIDENCE_THRESHOLD} 允许自动派工；低于阈值强制人工审核",
            },
            "safety_check": {
                "passed": state["safety"].get("passed", False),
                "violations": state["safety"].get("violations", []),
                "injection_blocked": state["injections"],
                "requires_approval": state["safety"].get("requires_approval", True),
            },
        }
        ok, errors = validate(payload, "six_elements")
        payload["schema_valid"] = ok
        payload["schema_errors"] = errors
        return payload


assemble_payload = DiagnosisOutputAssembler.assemble_payload
