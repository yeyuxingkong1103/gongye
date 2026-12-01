# -*- coding: utf-8 -*-
"""任务4：诊断置信度评估与决策（含校准）。

置信度不是模型自报分数，而是由四类可解释证据加权得到：
    confidence = 0.35*检索相关性 + 0.25*图谱覆盖 + 0.20*SCADA一致性
                 + 0.20*证据完整性 - 惩罚项
并规定：<0.75 必须转人工审核；SCADA 为 MOCK/缺失时降低证据等级。
"""
from __future__ import annotations

from typing import Dict, List

from ..common.config import CONFIG


class ConfidenceEngine:
    """可解释置信度计算器。"""

    WEIGHTS = {"retrieval": 0.35, "graph": 0.25, "scada": 0.20, "evidence": 0.20}

    def score(self, retrieval: float, graph: float, scada: float, evidence: float,
              penalties: List[float] | None = None) -> Dict:
        penalties = penalties or []
        base = (self.WEIGHTS["retrieval"] * _clip(retrieval) +
                self.WEIGHTS["graph"] * _clip(graph) +
                self.WEIGHTS["scada"] * _clip(scada) +
                self.WEIGHTS["evidence"] * _clip(evidence))
        conf = _clip(base - sum(penalties))
        return {
            "score": round(conf, 4),
            "components": {"retrieval": round(_clip(retrieval), 3),
                           "graph": round(_clip(graph), 3),
                           "scada": round(_clip(scada), 3),
                           "evidence_completeness": round(_clip(evidence), 3)},
            "penalty": round(sum(penalties), 3),
            "threshold": CONFIG.CONFIDENCE_THRESHOLD,
            "strategy": "auto" if conf >= CONFIG.CONFIDENCE_THRESHOLD else "manual_review",
            "formula": ("0.35*检索 + 0.25*图谱 + 0.20*SCADA + 0.20*证据完整 - 惩罚"
                        f"（阈值 {CONFIG.CONFIDENCE_THRESHOLD}）"),
        }

    @staticmethod
    def scada_consistency(points: List[Dict], expected_overcurrent: bool) -> float:
        """现场数据与候选根因的一致性：数据缺失/MOCK 一律降级。"""
        valid = [p for p in points if p.get("value") is not None and p.get("quality") == "GOOD"]
        if not valid:
            return 0.2
        currents = [float(p["value"]) for p in valid if "CURRENT" in p["xid"].upper()]
        temps = [float(p["value"]) for p in valid if "TEMP" in p["xid"].upper()]
        overcurrent = any(c > 320 for c in currents)
        overtemp = any(t > 85 for t in temps)
        consistency = 0.5
        if expected_overcurrent and overcurrent:
            consistency += 0.25
        if overtemp:
            consistency += 0.15
        if all(p.get("data_status") == "REAL" for p in valid):
            consistency += 0.1
        elif any(p.get("data_status") == "MOCK" for p in valid):
            consistency -= 0.15   # 模拟数据降低证据等级
        return _clip(consistency)

    @staticmethod
    def calibrate(rows: List[Dict], bins: int = 5) -> Dict:
        """用评测集校准：输入 [{confidence, correct}]，输出 Brier 与 ECE。"""
        if not rows:
            return {"brier": None, "ece": None, "bins": []}
        brier = sum((r["confidence"] - float(r["correct"])) ** 2 for r in rows) / len(rows)
        bucket: Dict[int, List[Dict]] = {}
        for r in rows:
            idx = min(bins - 1, int(r["confidence"] * bins))
            bucket.setdefault(idx, []).append(r)
        ece, detail = 0.0, []
        for idx in sorted(bucket):
            items = bucket[idx]
            avg_conf = sum(i["confidence"] for i in items) / len(items)
            acc = sum(float(i["correct"]) for i in items) / len(items)
            ece += (len(items) / len(rows)) * abs(avg_conf - acc)
            detail.append({"bin": f"{idx / bins:.1f}-{(idx + 1) / bins:.1f}",
                           "count": len(items), "avg_confidence": round(avg_conf, 3),
                           "accuracy": round(acc, 3)})
        return {"brier": round(brier, 4), "ece": round(ece, 4), "bins": detail}


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))
