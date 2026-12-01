"""多源证据融合 + 置信度评估（工单任务3/4）。

- 证据三分类 confirmed/candidate/to_verify；每条带 data_status 与 source_type。
- 历史案例一律 HISTORICAL_CASE + candidate，绝不当作当前故障 confirmed。
- 置信度 = 检索相关性/图谱关联/SCADA一致性/证据完整性 加权，输出计算依据。
- 该分数是规则加权分，不是模型自报概率（宪法：不得把模型自报当真实概率）。
"""
from __future__ import annotations

import re
from typing import Any

from state import (
    CANDIDATE, CONFIRMED, HISTORICAL_CASE, KNOWLEDGE, MOCK, MEMORY,
    REAL_KB, TO_VERIFY, CONFIDENCE_THRESHOLD, Evidence,
)

WEIGHTS = {"retrieval": 0.30, "graph": 0.20, "scada": 0.30, "completeness": 0.20}
FORMULA = "0.30*retrieval + 0.20*graph + 0.30*scada + 0.20*completeness - penalty"


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]", (text or "").lower())


def _coverage(query: str, text: str) -> float:
    q = [t for t in set(_tokens(query)) if len(t) >= 2]
    if not q:
        return 0.0
    hay = set(_tokens(text))
    return round(sum(1 for t in q if t in hay) / len(q), 4)


def _clamp(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 4)


def fuse_evidence(normalized_query: str, retrieval: dict, scada_data: dict,
                  memory: list[dict] | None = None) -> dict:
    """把检索/图谱/SCADA/记忆统一为证据链，分 confirmed/candidate/to_verify。"""
    evidence: list[Evidence] = []
    top3 = (retrieval or {}).get("top3", []) or []
    scores = [float(t.get("rerank_score") or t.get("score") or 0.0) for t in top3]
    smax = max(scores) or 1.0
    for i, t in enumerate(top3):
        is_safety = "安全红线" in (t.get("doc") or "")
        rel = _clamp((scores[i] / smax) * 0.6 + _coverage(normalized_query, t.get("text", "")) * 0.4)
        evidence.append(Evidence(
            evidence_id=f"KB-{i+1}",
            content=(t.get("text") or "")[:400],
            source=t.get("source") or t.get("doc", ""),
            section=t.get("section", ""),
            # 安全红线是现行规程（REAL_KB）；案例库内容是历史案例，不得当当前故障
            data_status=REAL_KB if is_safety else HISTORICAL_CASE,
            source_type=KNOWLEDGE,
            status=CONFIRMED if is_safety else CANDIDATE,
            relevance=rel,
            graph_link=0.0,
            reason="现行安全规程" if is_safety else "历史案例仅供候选参考，非当前故障确认",
        ))

    graph = (retrieval or {}).get("graph", {}) or {}
    for j, m in enumerate((graph.get("matches") or [])[:5]):
        evidence.append(Evidence(
            evidence_id=f"G-{j+1}",
            content=f"案例{m.get('case_no', '?')}｜{m.get('text', '')[:200]}",
            source=str(m.get("source") or "wo03-1_knowledge_graph"),
            section=f"案例{m.get('case_no', '?')}",
            data_status=REAL_KB,
            source_type=KNOWLEDGE,
            status=CANDIDATE,
            relevance=0.5,
            graph_link=_clamp(float(m.get("score", 0.0))),
            reason="图谱关联关系，仍需现场验证",
        ))

    for p in (scada_data or {}).get("points", []):
        if p.get("degraded"):
            evidence.append(Evidence(
                evidence_id=f"SCADA-{p['xid']}", source="Scada-LTS(MOCK-FALLBACK)",
                metric=p["xid"], value=None, quality="UNAVAILABLE", unit="",
                data_status=MOCK, source_type=KNOWLEDGE, status=TO_VERIFY,
                relevance=0.0, graph_link=0.0,
                reason="超时/重试后降级，数据不可用，已降低证据等级",
            ))
        else:
            evidence.append(Evidence(
                evidence_id=f"SCADA-{p['xid']}", source=p.get("source", "Scada-LTS(MOCK)"),
                metric=p["xid"], value=p.get("value"), quality=p.get("quality"),
                unit=p.get("unit", ""), section=p.get("threshold", ""),
                data_status=MOCK, source_type=KNOWLEDGE, status=CONFIRMED,
                relevance=0.6, graph_link=0.0,
                reason="现场仿真测点（MOCK），非真实现场采集",
            ))
    for a in (scada_data or {}).get("alarms", []):
        evidence.append(Evidence(
            evidence_id=f"ALARM-{a.get('code', '?')}", source="Scada-LTS(MOCK)",
            content=a.get("desc", ""), section=a.get("code", ""),
            data_status=MOCK, source_type=KNOWLEDGE, status=TO_VERIFY,
            relevance=0.7, graph_link=0.0,
            reason="活跃告警（MOCK），待现场确认后方可作为判断依据",
        ))
    for k, mem in enumerate(memory or []):
        evidence.append(Evidence(
            evidence_id=f"MEM-{k+1}", source=mem.get("source", "long_term_memory"),
            content=mem.get("content", "")[:300],
            data_status=HISTORICAL_CASE, source_type=MEMORY, status=CANDIDATE,
            relevance=float(mem.get("relevance", 0.3)), graph_link=0.0,
            reason="跨会话历史记忆，source_type=MEMORY，不得当当前证据",
        ))

    grouped = {CANDIDATE: [], CONFIRMED: [], TO_VERIFY: []}
    for e in evidence:
        grouped[e["status"]].append(e)
    return {
        "evidence": evidence,
        CONFIRMED: grouped[CONFIRMED],
        CANDIDATE: grouped[CANDIDATE],
        TO_VERIFY: grouped[TO_VERIFY],
        "counts": {k: len(v) for k, v in grouped.items()},
        "total": len(evidence),
        "source_type_counts": {
            KNOWLEDGE: sum(1 for e in evidence if e["source_type"] == KNOWLEDGE),
            MEMORY: sum(1 for e in evidence if e["source_type"] == MEMORY),
        },
    }


def compute_confidence(bundle: dict, scada_data: dict, retrieval: dict,
                       fault_codes: list[str] | None = None) -> dict:
    """四维加权置信度 + 计算依据；返回是否需要人工审核。"""
    ev = bundle.get("evidence", [])

    # 1) 检索相关性：Top3 相关性加权（首位权重递减）
    rels = sorted([float(e.get("relevance", 0.0)) for e in ev
                   if e.get("source_type") == KNOWLEDGE and e.get("data_status") == HISTORICAL_CASE],
                  reverse=True)
    retrieval_score = _clamp(sum(r * w for r, w in zip(rels, (0.6, 0.3, 0.1))) / 1.0) if rels else 0.0

    # 2) 图谱关联：最强图谱链接
    graph_score = max([float(e.get("graph_link", 0.0)) for e in ev] or [0.0])

    # 3) SCADA 一致性：好点比例 + 越限 + 活跃告警 - 降级惩罚
    pts = (scada_data or {}).get("points", [])
    good = [p for p in pts if not p.get("degraded") and p.get("quality") == "GOOD"]
    degraded = [p for p in pts if p.get("degraded")]
    alarms = (scada_data or {}).get("alarms", [])
    s = 0.6 * (len(good) / len(pts) if pts else 0.0)
    s += 0.2 if any(p.get("over_limit") for p in pts) else 0.0
    s += 0.2 if alarms else 0.0
    s -= 0.3 * (len(degraded) / len(pts) if pts else 0.0)
    scada_score = _clamp(s)

    # 4) 证据完整性：三分类覆盖 + 安全证据 + 证据量
    counts = bundle.get("counts", {})
    c = 0.3 if counts.get(CONFIRMED) else 0.0
    c += 0.3 if counts.get(CANDIDATE) else 0.0
    c += 0.2 if counts.get(TO_VERIFY) else 0.0
    c += 0.2 if any("安全红线" in (e.get("source") or "") for e in ev) else 0.0

    penalty = 0.0
    penalties: list[str] = []
    # 防御：历史案例若被标为 confirmed，扣分（不得把历史案例当当前故障）
    bad = [e for e in ev if e.get("status") == CONFIRMED and e.get("data_status") == HISTORICAL_CASE]
    if bad:
        penalty += 0.15
        penalties.append("历史案例误作当前确认证据 -0.15")
    if (retrieval or {}).get("reranker_status") == "fallback":
        penalty += 0.05
        penalties.append("Reranker降级 -0.05")

    # 故障码一致性加分：用户报码与活跃告警码一致（强一致性证据，仍为MOCK）
    alarm_codes = {str(a.get("code", "")).upper() for a in (scada_data or {}).get("alarms", [])}
    user_codes = {str(x).upper() for x in (fault_codes or [])}
    code_match = sorted(alarm_codes & user_codes)
    bonus = 0.12 if code_match else 0.0

    raw = (WEIGHTS["retrieval"] * retrieval_score + WEIGHTS["graph"] * graph_score +
           WEIGHTS["scada"] * scada_score + WEIGHTS["completeness"] * c + bonus - penalty)
    score = _clamp(raw)
    return {
        "score": score,
        "weights": dict(WEIGHTS),
        "components": {"retrieval": retrieval_score, "graph": graph_score,
                       "scada": scada_score, "completeness": _clamp(c)},
        "code_consistency": {"matched": code_match, "bonus": bonus},
        "formula": FORMULA + " + code_bonus",
        "basis": (f"检索={retrieval_score}(Top3相关性加权), 图谱={graph_score}(最强关联), "
                  f"SCADA={scada_score}({len(good)}好点/{len(degraded)}降级/{len(alarms)}告警), "
                  f"完整性={_clamp(c)}(确认/候选/待验/安全四覆盖), "
                  f"故障码一致={code_match}(+{bonus}), 惩罚={penalty}"),
        "penalties": penalties,
        "threshold": CONFIDENCE_THRESHOLD,
        "requires_human_review": score < CONFIDENCE_THRESHOLD,
        "is_probability": False,
        "disclaimer": "规则加权分，非模型自报概率；须经黄金集校准",
    }
