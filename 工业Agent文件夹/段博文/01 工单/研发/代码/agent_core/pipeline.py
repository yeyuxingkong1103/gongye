"""诊断编排流水线（Mixin）：把各原子能力串成一次 diagnose 调用。

与 FaultDiagnosisService 拆分在同一包内，避免单文件超过 300 行；
类本身不持有状态，只依赖宿主提供的 normalize / verify_scada / check_spares 等能力。
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from scada_connector.config import ErpConfig


class DiagnosisPipelineMixin:
    """一次诊断 = 归一 → 检索 → SCADA 校验 → 安全守卫 → 组单 → 核件 → 派工。"""

    # 宿主类需提供：normalize / select_case / verify_scada / _build_steps /
    # check_spares / dispatch / guard / weights

    def _mark(self, trace: List[Dict[str, Any]], name: str, started: float, **detail: Any) -> float:
        """记录一步耗时并返回新的计时起点。"""
        trace.append(
            {
                "step": name,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                **detail,
            }
        )
        return time.perf_counter()

    def _compose(self, scenario: Dict[str, Any], device_id: str, site_id: str, score: float,
                 evidence: List[Dict[str, Any]], steps: List[Dict[str, Any]],
                 spares: List[Dict[str, Any]], shortage: bool, draft: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """按 6 要素 Schema 组装工单 JSON。"""
        return {
            "fault_classification": {
                "device_id": device_id,
                "fault_type": scenario["fault_type"],
                "fault_code": scenario["fault_code"],
                "root_cause": scenario["root_cause"],
            },
            "confidence_score": score,
            "evidence_sources": evidence,
            "repair_steps_with_safety": steps,
            "required_spares": spares,
            "estimated_hours_and_level": {
                "estimated_hours": scenario["hours"],
                "urgency_level": scenario["urgency"],
                "assignee_skill_required": scenario["skill"],
            },
            "site_id": site_id,
            "spare_shortage_warning": shortage,
            "transfer_draft_no": (draft or {}).get("draft_no", ""),
            "dispatch_mode": "AUTO" if score >= self.weights.threshold else "MANUAL_REVIEW",
        }

    def diagnose(
        self,
        query: str,
        device_id: str,
        site_id: str = ErpConfig.SITE_ID,
        steps_override: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """全链路诊断入口，返回含每步耗时的完整结果字典。"""
        trace: List[Dict[str, Any]] = []
        started = time.perf_counter()

        # ① 黑话归一 + 故障码抽取
        normalized = self.normalize(query)
        started = self._mark(trace, "normalize", started,
                             terms=normalized["terms"], codes=normalized["codes"])

        # ② 案例检索（模拟 Dense+BM25 召回 + 图谱锚定）
        scenario = self.select_case(query, normalized)
        started = self._mark(trace, "retrieve", started,
                             case=scenario["case_section"], match_rate=scenario["match_rate"],
                             graph_score=scenario["graph_score"])

        # ③ SCADA 实测交叉校验
        v_scada, scada_evidence, degraded = self.verify_scada(scenario)
        started = self._mark(trace, "scada_verify", started,
                             v_scada=v_scada, degraded=degraded,
                             evidence=scada_evidence.get("value", scada_evidence.get("reason", "")))

        # ④ 安全守卫：首条 LOTO 五要素 + 危险动作黑名单
        steps = steps_override if steps_override is not None else self._build_steps(scenario)
        passed, issues = self.guard.validate(steps)
        k_safety = self.guard.completeness(steps)
        started = self._mark(trace, "safety_guard", started,
                             passed=passed, k_safety=k_safety, issues=issues)

        # ⑤ 置信度加权（SCADA 不可用时封顶 0.74 强制人工）
        score = self.weights.score(scenario["match_rate"], scenario["graph_score"], v_scada, k_safety)
        if degraded:
            score = min(score, 0.74)

        evidence: List[Dict[str, Any]] = [
            {"source": scenario["case_source"], "section": scenario["case_section"],
             "match_rate": scenario["match_rate"]},
            {"source": "故障-报警码-根因图谱", "section": f"{scenario['fault_code']} → {scenario['root_cause']}",
             "match_rate": scenario["graph_score"]},
        ]
        if not degraded:
            evidence.append(scada_evidence)

        # ⑥ 安全不通过：直接拦截，不核件不派工
        if not passed:
            started = self._mark(trace, "compose", started, confidence=score, blocked=True)
            return {
                "query": query,
                "device_id": device_id,
                "site_id": site_id,
                "normalized": normalized,
                "case": scenario["case_section"],
                "confidence": {"score": score, "threshold": self.weights.threshold,
                               "components": {"s_retrieval": scenario["match_rate"],
                                              "m_graph": scenario["graph_score"],
                                              "v_scada": v_scada, "k_safety": k_safety}},
                "safety": {"passed": False, "issues": issues},
                "workorder": None,
                "erp": None,
                "eam": None,
                "status": "SAFETY_REJECTED",
                "degraded": degraded,
                "trace": trace,
            }

        # ⑦ ERP 核备件（缺件则标记 + 调拨草稿）
        try:
            erp = self.check_spares(scenario, site_id)
        except Exception as exc:  # ERP 不可用：记录告警并强制人工
            erp = {"spares": [], "shortage": False, "draft": None, "error": str(exc)}
            score = min(score, 0.74)
        started = self._mark(trace, "erp_check", started,
                             shortage=erp["shortage"], draft=(erp.get("draft") or {}).get("draft_no"))

        # ⑧ 组装 6 要素并派工
        workorder = self._compose(scenario, device_id, site_id, score, evidence, steps,
                                  erp["spares"], erp["shortage"], erp.get("draft"))
        started = self._mark(trace, "compose", started, confidence=score,
                             dispatch_mode=workorder["dispatch_mode"])
        eam = self.dispatch(workorder)
        started = self._mark(trace, "dispatch", started, status=eam.get("status"))

        status = eam.get("status") or "DISPATCH_FAILED"
        return {
            "query": query,
            "device_id": device_id,
            "site_id": site_id,
            "normalized": normalized,
            "case": scenario["case_section"],
            "confidence": {"score": score, "threshold": self.weights.threshold,
                           "components": {"s_retrieval": scenario["match_rate"],
                                          "m_graph": scenario["graph_score"],
                                          "v_scada": v_scada, "k_safety": k_safety}},
            "safety": {"passed": True, "issues": []},
            "workorder": workorder,
            "erp": erp,
            "eam": eam,
            "status": status,
            "degraded": degraded,
            "trace": trace,
        }
