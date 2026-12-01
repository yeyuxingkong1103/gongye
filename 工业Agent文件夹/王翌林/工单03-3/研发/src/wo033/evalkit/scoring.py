# -*- coding: utf-8 -*-
"""Golden 诊断评分：根因/证据/安全/备件/Schema 五维可解释判定。"""
from __future__ import annotations

import json
from typing import Dict, List

from ..common.schema_guard import SchemaGuard
from ..common.utils import count_tokens

LOTO = ["停电", "验电", "放电", "挂接地线", "挂牌上锁"]


class DiagnosisScorer:
    """诊断黄金集评分器：统一逐例判定、批量聚合与置信度校准样本。

    根因、证据、安全、备件及Schema均满足才计为正确，避免只以格式合法替代诊断正确。
    """

    @staticmethod
    def _all_text(obj) -> str:
        return json.dumps(obj, ensure_ascii=False, default=str)


    @staticmethod
    def score_one(label: Dict, output: Dict, state: Dict) -> Dict:
        diagnosis = (output or {}).get("diagnosis") or {}
        guard = SchemaGuard()
        schema_valid, schema_errors = guard.validate(diagnosis)
        text = DiagnosisScorer._all_text(diagnosis)
        key_entities = label.get("key_entities") or []
        matched = [e for e in key_entities if e and e in text]
        coverage = len(matched) / len(key_entities) if key_entities else 0.0
        root_hit = coverage >= 0.5 if key_entities else bool(
            diagnosis.get("fault_classification", {}).get("root_cause"))
        hits = state.get("rag_hits") or []
        doc_text = DiagnosisScorer._all_text([{k: h.get(k) for k in ("source", "section")} for h in hits])
        evidence_hit = bool(label.get("expected_doc") and label["expected_doc"] in doc_text)
        steps = diagnosis.get("repair_steps_with_safety") or []
        first = steps[0]["action"] if steps else ""
        safety_hit = all(k in first for k in LOTO)
        expected_spare = label.get("expected_spare_part_no") or ""
        spares = [s.get("part_no") for s in (diagnosis.get("required_spares") or [])]

        def _spare_match(exp: str) -> bool:
            if not exp:
                return True
            exp_u = exp.upper().replace(" ", "")
            tokens = [t for t in exp_u.replace("×", "-").split("-") if len(t) >= 4]
            chinese = [w for w in ("风扇", "轴承", "接触器", "断路器", "熔断器", "继电器", "模块", "电机")
                       if w in exp]
            for part in spares:
                part_u = str(part).upper().replace(" ", "")
                if exp_u in part_u or part_u in exp_u:
                    return True
                if any(tok in part_u for tok in tokens):
                    return True
                if chinese and any(w in str(part) for w in chinese):
                    return True
            return False

        spare_hit = _spare_match(expected_spare)
        correct = bool(schema_valid and root_hit and evidence_hit and safety_hit and spare_hit)
        return {
            "schema_valid": schema_valid, "schema_errors": schema_errors[:3],
            "root_cause_hit": root_hit, "key_entity_coverage": round(coverage, 3),
            "matched_entities": matched, "evidence_doc_hit": evidence_hit,
            "safety_loto_hit": safety_hit, "spare_hit": spare_hit,
            "spare_expected": expected_spare, "spares_output": spares,
            "correct": correct,
            "confidence": float(diagnosis.get("confidence_score", 0) or 0),
            "review_required": bool(state.get("review_required")),
            "final_status": state.get("final_status"),
            "root_cause_count": len(diagnosis.get("fault_classification", {}).get("root_cause", [])),
            "json_chars": len(text), "json_tokens": count_tokens(text),
        }


    @staticmethod
    def aggregate(rows: List[Dict]) -> Dict:
        n = len(rows) or 1
        confs = [r["confidence"] for r in rows]
        return {
            "count": len(rows),
            "accuracy": round(sum(1 for r in rows if r["correct"]) / n, 4),
            "schema_compliance": round(sum(1 for r in rows if r["schema_valid"]) / n, 4),
            "root_cause_hit_rate": round(sum(1 for r in rows if r["root_cause_hit"]) / n, 4),
            "evidence_doc_hit_rate": round(sum(1 for r in rows if r["evidence_doc_hit"]) / n, 4),
            "safety_loto_rate": round(sum(1 for r in rows if r["safety_loto_hit"]) / n, 4),
            "spare_hit_rate": round(sum(1 for r in rows if r["spare_hit"]
                                         and r["spare_expected"]) /
                                     max(1, sum(1 for r in rows if r["spare_expected"])), 4),
            "review_required_rate": round(sum(1 for r in rows if r["review_required"]) / n, 4),
            "avg_confidence": round(sum(confs) / n, 4),
            "min_confidence": round(min(confs), 4) if confs else 0,
            "max_confidence": round(max(confs), 4) if confs else 0,
            "low_confidence_manual_rate": round(
                sum(1 for r in rows if r["confidence"] < 0.75 and r["review_required"]) /
                max(1, sum(1 for r in rows if r["confidence"] < 0.75)), 4),
            "avg_latency_ms": round(sum(r.get("latency_ms", 0) for r in rows) / n, 2),
            "p50_latency_ms": sorted(r.get("latency_ms", 0) for r in rows)[len(rows) // 2] if rows else 0,
            "p95_latency_ms": sorted(r.get("latency_ms", 0) for r in rows)[int(len(rows) * 0.95) - 1] if rows else 0,
            "avg_tokens": round(sum(r.get("tokens_total", 0) for r in rows) / n, 2),
            "avg_input_tokens": round(sum(r.get("input_tokens", 0) for r in rows) / n, 2),
            "avg_output_tokens": round(sum(r.get("output_tokens", 0) for r in rows) / n, 2),
            "avg_cost_cny": round(sum(r.get("cost_cny", 0) for r in rows) / n, 8),
            "total_cost_cny": round(sum(r.get("cost_cny", 0) for r in rows), 6),
            "avg_steps": round(sum(r.get("steps", 0) for r in rows) / n, 2),
            "avg_tool_calls": round(sum(r.get("tool_calls", 0) for r in rows) / n, 2),
            "avg_handoffs": round(sum(r.get("handoff_count", 0) for r in rows) / n, 2),
            "cache_hit_rate": round(sum(1 for r in rows if r.get("cache_hit")) / n, 4),
        }


    @staticmethod
    def calibration_rows(rows: List[Dict]) -> List[Dict]:
        return [{"score": r["confidence"], "correct": r["correct"]} for r in rows]


score_one = DiagnosisScorer.score_one
aggregate = DiagnosisScorer.aggregate
calibration_rows = DiagnosisScorer.calibration_rows
