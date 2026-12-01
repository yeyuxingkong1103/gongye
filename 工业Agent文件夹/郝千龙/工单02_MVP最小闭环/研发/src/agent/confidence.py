# -*- coding: utf-8 -*-
"""诊断置信度评估（工单 03-3 任务 4）。

置信度不是模型"自报"的分数，而是由可解释的多源证据规则计算：
    C = 检索证据(0.30) + 图谱关联(0.20) + 现场数据一致性(0.22)
        + 安全校验(0.10) + 证据完整性(0.08) - 冲突惩罚

初始阈值须用 Golden Test Set 校准（本仓库 eval/eval_gate.py 提供校准入口）。
低于 0.75 一律转人工审核。
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


class ConfidenceEvaluator:
    """可解释置信度评估器。"""

    THRESHOLD = 0.75

    def __init__(self, threshold: float = 0.75) -> None:
        self.threshold = threshold

    # ------------------------------------------------------------------
    @staticmethod
    def _retrieval_score(retrieval: Dict[str, Any], fault_codes: List[str]) -> Tuple[float, str]:
        results = retrieval.get("results", [])
        if not results:
            return 0.0, "无检索结果"
        codes = {c.upper() for c in fault_codes}
        top = results[0]
        top_meta = top.get("metadata", {})
        top_code = (top_meta.get("fault_code") or "").upper()
        text_upper = (top.get("text") or "").upper()
        if codes and top_code in codes:
            return 0.30, f"Top-1 精确命中故障码 {top_code}"
        if codes and any(c in text_upper for c in codes):
            return 0.24, "Top-3 命中故障码"
        if top.get("score", 0) > 0:
            return 0.12, "语义相关但未命中短码"
        return 0.05, "弱相关"

    @staticmethod
    def _graph_score(graph: Dict[str, Any]) -> Tuple[float, str]:
        paths = graph.get("paths", []) or []
        if any("ROOT_CAUSE" in p for p in paths):
            return 0.20, f"图谱提供 {len(paths)} 条根因路径"
        if paths:
            return 0.10, "图谱仅提供关联关系"
        return 0.0, "图谱无匹配实体"

    @staticmethod
    def _scada_score(scada: Dict[str, Any]) -> Tuple[float, str]:
        points = (scada or {}).get("points", {})
        if not points:
            return 0.0, "未获取 SCADA 数据"
        available = [p for p in points.values() if p.get("available")]
        if not available:
            return 0.0, "SCADA 数据不可用（已降级）"
        abnormal = 0
        for p in available:
            thr = p.get("threshold")
            val = p.get("value")
            if thr and val is not None and (val < thr[0] or val > thr[1]):
                abnormal += 1
        if abnormal:
            return 0.22, f"现场 {abnormal} 个测点越限，与知识库推断一致"
        return 0.14, "现场数据正常，不能支持故障推断"

    @staticmethod
    def _safety_score(safety: Dict[str, Any]) -> Tuple[float, str]:
        if safety.get("passed"):
            return 0.10, "安全红线校验通过"
        return -0.20, "安全校验未通过"

    @staticmethod
    def _completeness_score(evidence: List[Dict[str, Any]]) -> Tuple[float, str]:
        types = {e.get("evidence_type") for e in evidence}
        if len(types) >= 2:
            return 0.08, f"证据覆盖 {len(types)} 类来源"
        return 0.03, "证据来源单一"

    # ------------------------------------------------------------------
    def evaluate(self, retrieval: Dict[str, Any], graph: Dict[str, Any],
                 scada: Dict[str, Any], safety: Dict[str, Any],
                 evidence: List[Dict[str, Any]],
                 candidates: List[Dict[str, str]]) -> Tuple[float, Dict[str, Any]]:
        """计算置信度并返回 (分数, 可解释明细)。"""
        fault_codes = (retrieval or {}).get("entities", {}).get("fault_codes", [])
        parts = []
        total = 0.0
        for name, (score, reason) in (
            ("retrieval", self._retrieval_score(retrieval, fault_codes)),
            ("graph", self._graph_score(graph)),
            ("scada", self._scada_score(scada)),
            ("safety", self._safety_score(safety)),
            ("completeness", self._completeness_score(evidence)),
        ):
            total += score
            parts.append({"component": name, "score": round(score, 3), "reason": reason})

        # 冲突惩罚：候选根因过多说明证据不足
        penalty = 0.0
        if len(candidates) > 3:
            penalty = 0.08
            parts.append({"component": "conflict", "score": -penalty,
                          "reason": f"候选根因 {len(candidates)} 个，存在证据冲突"})

        score = max(0.05, min(0.95, total - penalty))
        detail = {
            "score": round(score, 3),
            "threshold": self.threshold,
            "components": parts,
            "need_human_review": score < self.threshold,
            "formula": "检索0.30 + 图谱0.20 + SCADA0.22 + 安全0.10 + 完整性0.08 - 冲突",
            "calibration": "初始规则阈值，须以 Golden Test Set 校准，不作为真实概率",
        }
        return round(score, 3), detail
