"""工单6（03-3）—— 工业多源证据融合。

把检索证据、图谱五元组、SCADA 实时读数统一组织为诊断证据链，区分
「已确认事实 / 候选根因 / 待现场验证项」，并做一致性与冲突分析，避免
仅凭历史案例相似就下结论。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.models import Evidence, EvidenceType, ScadaReading   # noqa: E402
from scada_tool import ScadaClient                                # noqa: E402

# 故障码 -> 默认根因（图谱无结果时兜底）
CODE_CAUSE = {
    "ERR04": "逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损",
    "ERR02": "进线欠压/电网电压跌落",
    "ERR05": "运行过电流/负载突变",
}


@dataclass
class FusionResult:
    """证据融合结果。"""
    evidence_chain: List[dict] = field(default_factory=list)
    confirmed_facts: List[str] = field(default_factory=list)
    candidates: List[str] = field(default_factory=list)
    to_verify: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)
    scada_breaches: List[str] = field(default_factory=list)
    spares: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "evidence_chain": self.evidence_chain, "confirmed_facts": self.confirmed_facts,
            "candidates": self.candidates, "to_verify": self.to_verify,
            "conflicts": self.conflicts, "scada_breaches": self.scada_breaches,
            "spares": self.spares,
        }


class EvidenceFusion:
    """多源证据融合器。"""

    def __init__(self, scada: Optional[ScadaClient] = None) -> None:
        self.scada = scada or ScadaClient()

    def fuse(self, retrieval, codes: List[str], graph_evidence: List[dict],
             readings: List[ScadaReading], alarms: List[dict]) -> FusionResult:
        """融合四类证据。retrieval: RetrievalResult（含 .final）。"""
        chain: List[dict] = []
        # 1) 检索证据
        for hit in getattr(retrieval, "final", []):
            chain.append(Evidence(
                source=hit.chunk.source, section=hit.chunk.section,
                content=hit.chunk.content[:120], score=hit.rerank_score,
                evidence_type=EvidenceType.KNOWLEDGE.value,
            ).to_dict())
        # 2) 图谱证据 + 候选根因/备件
        candidates, spares = [], []
        for ge in graph_evidence:
            for rc in ge.get("root_causes", []):
                candidates.append(rc)
                chain.append(Evidence(source="Neo4j图谱", section=ge["fault_code"],
                                      content=rc, evidence_type=EvidenceType.GRAPH.value).to_dict())
            spares += ge.get("spares", [])
        # 3) SCADA 证据 + 已确认事实
        facts, breaches = [], []
        for r in readings:
            over = ScadaClient.check_threshold(r)
            chain.append(Evidence(
                source="Scada-LTS", section=r.xid, content=f"{r.metric}={r.value}{r.unit}",
                evidence_type=EvidenceType.SCADA.value, data_status=r.data_status,
            ).to_dict())
            if over is True:
                facts.append(f"{r.metric} {r.value}{r.unit} 超过阈值 {r.threshold}")
                breaches.append(r.metric)
        # 4) 活跃告警
        for a in alarms:
            chain.append(Evidence(source="Scada-LTS", section="ActiveAlarm",
                                  content=a.get("message", ""),
                                  evidence_type=EvidenceType.SCADA.value,
                                  data_status=a.get("data_status", "MOCK")).to_dict())

        # 候选根因兜底 + 待验证项
        if not candidates:
            candidates = [CODE_CAUSE.get(c, "待进一步确认") for c in codes] or ["待进一步确认"]
        to_verify = ["IGBT 模块是否击穿/散热硅脂是否干涸", "输出电缆对地绝缘是否 <5MΩ"]

        # 冲突分析
        conflicts = []
        if codes and not breaches:
            conflicts.append("检索判定存在故障，但 SCADA 未检测到测点超标")
        if breaches and not getattr(retrieval, "final", []):
            conflicts.append("SCADA 测点超标，但知识库未召回到对应依据")

        return FusionResult(
            evidence_chain=chain, confirmed_facts=facts, candidates=list(dict.fromkeys(candidates)),
            to_verify=to_verify, conflicts=conflicts, scada_breaches=breaches,
            spares=list(dict.fromkeys(spares)),
        )
