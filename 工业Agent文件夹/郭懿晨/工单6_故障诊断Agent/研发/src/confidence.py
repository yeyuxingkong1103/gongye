"""工单6（03-3）—— 诊断置信度评估。

结合检索相关性、图谱关联、现场数据一致性、证据完整性计算置信度；
低置信度（<0.75）转人工。分数是项目初始设计，须经 Golden Set 校准，
不得把模型自报分数直接当真实概率。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class ConfidenceResult:
    """置信度结果与计算依据。"""
    score: float
    components: dict = field(default_factory=dict)
    rationale: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"score": self.score, "components": self.components, "rationale": self.rationale}


class ConfidenceEvaluator:
    """置信度计算器（加权规则）。"""

    # 权重：检索 0.40 / 图谱 0.25 / 现场数据 0.20 / 完整性 0.15
    W_RETRIEVAL = 0.40
    W_GRAPH = 0.25
    W_SCADA = 0.20
    W_COMPLETE = 0.15

    def __init__(self, threshold: float = 0.75) -> None:
        self.threshold = threshold

    def evaluate(self, retrieval, fusion, completeness: float) -> ConfidenceResult:
        """计算综合置信度并给出依据。"""
        # 1) 检索相关性：取 Top 命中精排分（0-1）
        hits = getattr(retrieval, "final", [])
        retrieval_score = max((h.rerank_score for h in hits), default=0.0)
        # 2) 图谱关联
        graph_score = 1.0 if fusion.candidates and fusion.candidates[0] != "待进一步确认" else 0.4
        # 3) 现场数据一致性
        if fusion.scada_breaches:
            scada_score = 1.0
        elif fusion.evidence_chain:
            scada_score = 0.5
        else:
            scada_score = 0.3
        # 4) 完整性
        complete_score = round(max(0.0, min(1.0, completeness)), 2)
        # 冲突惩罚
        penalty = 0.15 * len(fusion.conflicts)

        raw = (self.W_RETRIEVAL * retrieval_score + self.W_GRAPH * graph_score +
               self.W_SCADA * scada_score + self.W_COMPLETE * complete_score) - penalty
        score = round(max(0.0, min(1.0, raw)), 4)

        rationale = [
            f"检索相关性={retrieval_score:.2f}(权重{self.W_RETRIEVAL})",
            f"图谱关联={graph_score:.2f}(权重{self.W_GRAPH})",
            f"现场一致性={scada_score:.2f}(权重{self.W_SCADA})",
            f"证据完整性={complete_score:.2f}(权重{self.W_COMPLETE})",
        ]
        if fusion.conflicts:
            rationale.append(f"冲突惩罚 -{penalty:.2f}：{'；'.join(fusion.conflicts)}")
        rationale.append("低置信度(<0.75)将转人工审核" if score < self.threshold else "置信度达标，可进入自动流")

        return ConfidenceResult(
            score=score,
            components={"retrieval": round(retrieval_score, 3), "graph": graph_score,
                        "scada": scada_score, "completeness": complete_score,
                        "penalty": round(penalty, 3)},
            rationale=rationale,
        )
