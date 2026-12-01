# -*- coding: utf-8 -*-
"""诊断置信度：四维可解释评分 + Golden Set 阈值校准。

公式（权重可从 研发/configs/agent/single.yaml 覆盖）：
    score = 0.35*检索相关性 + 0.25*图谱关联 + 0.20*现场一致性 + 0.20*证据完整性
再减去冲突/数据质量惩罚。模型自报分数不参与计算，最终输出以本模块为准。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from ..common.utils import clamp

DEFAULT_WEIGHTS = {"retrieval_relevance": 0.35, "graph_linkage": 0.25,
                   "field_consistency": 0.20, "evidence_completeness": 0.20}


class ConfidenceScorer:
    """诊断置信度：四维可解释评分 + Golden Set 阈值校准；集中维护该职责的数据与行为。"""
    def __init__(self, weights: Dict = None, threshold: float = 0.75) -> None:
        self.weights = {**DEFAULT_WEIGHTS, **(weights or {})}
        self.threshold = threshold

    # ---------------- 四个维度 ----------------
    @staticmethod
    def retrieval_relevance(hits: List[Dict], entities: Dict) -> Tuple[float, Dict]:
        if not hits:
            return 0.0, {"reason": "无检索证据"}
        scores = []
        for hit in hits[:3]:
            raw = hit.get("rerank_score")
            if raw is None:
                raw = hit.get("final_score", hit.get("rrf_score", 0.0))
            raw = float(raw or 0.0)
            scores.append(raw if 0 <= raw <= 1 else min(1.0, raw / 4.0))
        top1, mean3 = scores[0], sum(scores) / len(scores)
        terms = []
        for key in ("fault_codes", "components", "device_models"):
            terms.extend(str(t) for t in (entities.get(key) or []))
        text = " ".join((h.get("text") or "") + " " + (h.get("section") or "") for h in hits[:3]).upper()
        coverage = sum(1 for t in terms if t.upper() in text) / len(terms) if terms else 0.6
        score = clamp(0.5 * top1 + 0.3 * mean3 + 0.2 * coverage)
        return score, {"top1": round(top1, 3), "mean_top3": round(mean3, 3),
                       "entity_coverage": round(coverage, 3), "hits": len(hits)}

    @staticmethod
    def graph_linkage(graph: Dict) -> Tuple[float, Dict]:
        if not graph or not graph.get("found"):
            return 0.25, {"reason": "图谱未命中故障码，仅知识检索可用", "found": False}
        facts = graph.get("facts") or []
        causes = sum(len(f.get("causes", [])) for f in facts)
        paths = sum(len(f.get("paths", [])) for f in facts)
        spares = sum(len(f.get("spares", [])) for f in facts)
        safety = sum(1 for f in facts if f.get("safety"))
        score = 0.4 + min(0.25, causes * 0.05) + min(0.2, paths * 0.05) + \
            (0.1 if spares else 0.0) + (0.05 if safety else 0.0)
        return clamp(score), {"found": True, "faults": graph.get("faults", []),
                               "causes": causes, "paths": paths, "spares": spares,
                               "safety": safety}

    @staticmethod
    def field_consistency(scada: Dict) -> Tuple[float, Dict]:
        if not scada or scada.get("applicable") is False:
            return 0.6, {"reason": "设备未接入 SCADA，现场一致性按中性 0.6 计，不臆造数据"}
        if not scada.get("points"):
            return 0.35, {"reason": "SCADA 适用但无有效测点"}
        q = scada.get("quality_summary") or {}
        total = max(1, q.get("total", len(scada["points"])))
        good_ratio = q.get("good", 0) / total
        bad_ratio = (q.get("bad", 0) + q.get("stale", 0)) / total
        cross = scada.get("cross_check") or {}
        consistency = 0.55 + 0.35 * good_ratio
        if cross.get("consistency") == "CONFLICT":
            consistency += 0.10
        if scada.get("degraded"):
            consistency -= 0.25
        consistency -= 0.35 * bad_ratio
        if scada.get("data_status") == "HISTORICAL":
            consistency = min(consistency, 0.45)
        if scada.get("data_status") == "MOCK":
            consistency = min(consistency, 0.8)
        return clamp(consistency), {"good_ratio": round(good_ratio, 3),
                                     "bad_ratio": round(bad_ratio, 3),
                                     "data_status": scada.get("data_status"),
                                     "degraded": scada.get("degraded"),
                                     "violations": len(cross.get("violations", []))}

    @staticmethod
    def evidence_completeness(hits: List[Dict], graph: Dict, scada: Dict,
                              spares: List[Dict], safety: Dict, memory: List[Dict]) -> Tuple[float, Dict]:
        checks = {
            "knowledge_top3": len(hits) >= 3,
            "graph_facts": bool(graph and graph.get("found")),
            "scada": bool(scada and scada.get("points")),
            "spare": bool(spares),
            "safety_rules": bool(safety and safety.get("checks")),
            "memory": bool(memory),
        }
        weights = {"knowledge_top3": 0.30, "graph_facts": 0.25, "scada": 0.20,
                   "spare": 0.10, "safety_rules": 0.10, "memory": 0.05}
        if scada and scada.get("applicable") is False:
            weights.pop("scada")
        denom = sum(weights.values())
        score = sum(weights[k] for k, ok in checks.items() if ok and k in weights) / denom
        return clamp(score), {"checks": checks, "weighted": round(score, 3)}

    # ---------------- 主入口 ----------------
    def score(self, hits: List[Dict], entities: Dict, graph: Dict, scada: Dict,
              spares: List[Dict], safety: Dict, memory: List[Dict],
              conflicts: List[Dict] = None) -> Dict:
        retrieval, r_detail = self.retrieval_relevance(hits, entities)
        linkage, g_detail = self.graph_linkage(graph)
        field, f_detail = self.field_consistency(scada)
        complete, c_detail = self.evidence_completeness(hits, graph, scada, spares, safety, memory)
        dims = {"retrieval_relevance": retrieval, "graph_linkage": linkage,
                "field_consistency": field, "evidence_completeness": complete}
        base = sum(dims[k] * self.weights[k] for k in dims)
        conflicts = conflicts or []
        penalty = min(0.20, 0.05 * len(conflicts))
        if scada and scada.get("applicable") and scada.get("data_status") in {"HISTORICAL", "UNAVAILABLE"}:
            penalty += 0.05
        final = clamp(base - penalty)
        review_required = final < self.threshold
        return {
            "score": round(final, 4), "base_score": round(base, 4),
            "penalty": round(penalty, 4), "threshold": self.threshold,
            "review_required": review_required,
            "decision": "转人工审核" if review_required else "自动通过（高风险仍需审批）",
            "dimensions": {k: round(v, 4) for k, v in dims.items()},
            "weights": self.weights,
            "basis": {"retrieval": r_detail, "graph": g_detail,
                      "field": f_detail, "completeness": c_detail,
                      "conflicts": len(conflicts), "formula": self.formula()},
        }

    def formula(self) -> str:
        return " + ".join(f"{self.weights[k]}*{k}" for k in self.weights)


class ConfidenceCalibrator:
    """在 Golden Set 上做阈值扫描，报告自动通过覆盖率/精确率与推荐阈值。"""

    @staticmethod
    def sweep(rows: List[Dict], thresholds=None) -> Dict:
        """rows: [{"score": float, "correct": bool}]。"""
        thresholds = thresholds or [round(0.50 + i * 0.025, 3) for i in range(19)]
        curves = []
        for th in thresholds:
            auto = [r for r in rows if r["score"] >= th]
            manual = len(rows) - len(auto)
            precision = sum(1 for r in auto if r["correct"]) / len(auto) if auto else 0.0
            coverage = len(auto) / len(rows) if rows else 0.0
            curves.append({"threshold": th, "auto_count": len(auto), "manual_count": manual,
                           "auto_precision": round(precision, 4),
                           "coverage": round(coverage, 4)})
        feasible = [c for c in curves if c["coverage"] >= 0.6 and c["auto_precision"] >= 0.9]
        recommended = min(feasible, key=lambda c: c["threshold"]) if feasible else \
            max(curves, key=lambda c: (c["auto_precision"] * c["coverage"]))
        # Brier / ECE
        brier = sum((r["score"] - (1.0 if r["correct"] else 0.0)) ** 2 for r in rows) / len(rows) if rows else 0
        return {"n": len(rows), "curve": curves, "recommended": recommended,
                "brier_score": round(brier, 4),
                "note": "阈值仅用于校准置信度，低置信度<0.75 仍 100% 转人工的安全下限不降低"}
