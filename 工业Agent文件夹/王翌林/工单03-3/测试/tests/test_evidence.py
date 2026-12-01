# -*- coding: utf-8 -*-
"""多源证据融合、四维置信度与 Golden 评分测试。"""
from __future__ import annotations

from conftest import make_diagnosis

from wo033.evidence.confidence import ConfidenceCalibrator, ConfidenceScorer
from wo033.evidence.fusion import EvidenceFusion
from wo033.evalkit.scoring import aggregate, score_one

GRAPH = {
    "found": True, "faults": ["ERR04"],
    "facts": [{
        "fault_code": "ERR04",
        "causes": [{"name": "IGBT 模块异常或驱动电路失效"},
                   {"name": "散热风扇故障导致 IGBT 过温"}],
        "measures": [{"name": "更换 IGBT 模块"}], "spares": ["SP-INV-IGBT-03"],
        "safety": ["LOTO"], "paths": [{"from": "ERR04", "to": "IGBT"}],
    }],
}
HITS = [
    {"source": "doc#1", "section": "ERR04", "final_score": 0.92,
     "text": "ERR04 加速运行过电流，原因可能是 IGBT 模块异常或驱动电路失效。"},
    {"source": "doc#2", "section": "散热", "final_score": 0.88,
     "text": "变频器散热风扇故障会导致 IGBT 温度过高。"},
    {"source": "doc#3", "section": "安全", "final_score": 0.81,
     "text": "检修前必须执行 LOTO 五步并验电放电。"},
]


def _scada(status="MOCK"):
    return {
        "applicable": True, "data_status": status, "degraded": False,
        "points": [
            {"xid": "DP_INVERTER_01_TEMP", "name": "IGBT散热温度", "value": 88.0,
             "unit": "℃", "quality": "GOOD", "data_status": status, "status": "HIGH",
             "age_s": 1, "timestamp": 1700000000000,
             "threshold": {"min": None, "max": 75}},
            {"xid": "DP_CRANE_U_CURRENT", "name": "U相电流", "value": 214.0, "unit": "A",
             "quality": "GOOD", "data_status": status, "status": "OK", "age_s": 1,
             "timestamp": 1700000000000, "threshold": {"min": None, "max": 260}},
        ],
        "quality_summary": {"total": 2, "good": 2, "bad": 0, "stale": 0},
        "cross_check": {"consistency": "CONFLICT", "violations": ["IGBT 温度超限"],
                        "alarm_codes": ["ERR04"],
                        "checks": [{"check": "三相电流不平衡度", "value": 6.5}]},
    }


def _entities():
    return {"fault_codes": ["ERR04"], "components": ["IGBT"], "device_models": []}


# ---------------- 融合 ----------------
def test_alignment_fault_code_and_device():
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "ERR04 过温", _entities(), HITS, GRAPH, _scada(), [])
    alignment = fused["alignment"]
    assert alignment["fault_code"]["aligned"] is True
    assert alignment["all_aligned"] is True
    assert alignment["points"]


def test_mock_scada_never_confirms_root_cause():
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "ERR04 过温", _entities(), HITS, GRAPH, _scada(), [])
    assert fused["candidate_causes"]
    assert all(c["status"] != "已确认" for c in fused["candidate_causes"])
    mock_facts = [f for f in fused["confirmed_facts"] if f.get("data_status") == "MOCK"]
    assert mock_facts and all(f["confidence"] < 0.8 for f in mock_facts)


def test_fusion_layers_confirmed_candidates_to_verify():
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "ERR04 过温", _entities(), HITS, GRAPH, _scada(), [])
    assert fused["confirmed_facts"] and fused["to_verify"]
    assert any(f["source"] == "SAFETY_RULE" for f in fused["confirmed_facts"])
    assert fused["rule"].startswith("历史案例相似仅作候选")


def test_fusion_conflict_alarm_absent():
    scada = _scada()
    scada["cross_check"]["alarm_codes"] = []
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "设备报警停机", _entities(), HITS, GRAPH, scada, [])
    types = {c["type"] for c in fused["conflicts"]}
    assert "ALARM_ABSENT" in types


def test_fusion_data_quality_conflict():
    scada = _scada()
    scada["quality_summary"]["bad"] = 2
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "ERR04", _entities(), HITS, GRAPH, scada, [])
    assert any(c["type"] == "DATA_QUALITY" for c in fused["conflicts"])


def test_fusion_memory_reference_not_evidence():
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "ERR04", _entities(), HITS, GRAPH, _scada(), [{"summary": "上次同类故障"}])
    assert any(c["type"] == "MEMORY_REFERENCE" for c in fused["conflicts"])
    assert fused["data_provenance"]["MEMORY"] == 1


def test_provenance_splits_mock_and_knowledge():
    fused = EvidenceFusion("EQ-PORT-CRANE-03").fuse(
        "ERR04", _entities(), HITS, GRAPH, _scada(), [])
    prov = fused["data_provenance"]
    assert prov["SCADA_MOCK"] == 2 and prov["SCADA_REAL"] == 0
    assert prov["KNOWLEDGE"] >= 3


# ---------------- 置信度 ----------------
def test_confidence_has_four_dimensions_and_formula():
    result = ConfidenceScorer().score(HITS, _entities(), GRAPH, _scada(),
                                      [{"part_no": "SP-INV-IGBT-03"}],
                                      {"checks": [{"rule_id": "RED-01"}]}, [], [])
    assert set(result["dimensions"]) == {"retrieval_relevance", "graph_linkage",
                                         "field_consistency", "evidence_completeness"}
    assert abs(sum(result["weights"].values()) - 1.0) < 1e-9
    assert "retrieval_relevance" in result["basis"]["formula"]
    assert 0 <= result["score"] <= 1


def test_confidence_low_evidence_requires_review():
    result = ConfidenceScorer().score([], {}, {}, {"applicable": False},
                                      [], {}, [], [])
    assert result["score"] < 0.75
    assert result["review_required"] is True
    assert result["decision"] == "转人工审核"


def test_confidence_mock_caps_field_consistency():
    score, detail = ConfidenceScorer.field_consistency(_scada())
    assert score <= 0.8
    assert detail["data_status"] == "MOCK"


def test_confidence_conflict_penalty():
    base = ConfidenceScorer().score(HITS, _entities(), GRAPH, _scada(), [], {}, [], [])
    penalized = ConfidenceScorer().score(HITS, _entities(), GRAPH, _scada(), {}, {}, [],
                                         [{"type": "A"}, {"type": "B"}])
    assert penalized["score"] <= base["score"]
    assert penalized["penalty"] > base["penalty"]


def test_calibrator_sweep_recommends_threshold():
    rows = [{"score": 0.9, "correct": True}, {"score": 0.85, "correct": True},
            {"score": 0.6, "correct": True}, {"score": 0.55, "correct": False}]
    report = ConfidenceCalibrator.sweep(rows)
    assert report["n"] == 4
    assert "threshold" in report["recommended"]
    assert report["brier_score"] >= 0


# ---------------- Golden 评分 ----------------
def test_score_one_full_hit():
    diagnosis = make_diagnosis(required_spares=[{"part_no": "SP-INV-IGBT-03",
                                                "quantity": 1, "stock_status": "PENDING_CHECK"}])
    label = {"key_entities": ["ERR04", "IGBT"], "expected_doc": "doc#1",
             "expected_spare_part_no": "SP-INV-IGBT-03"}
    row = score_one(label, {"diagnosis": diagnosis},
                    {"rag_hits": HITS, "review_required": True, "final_status": "WAITING_REVIEW"})
    assert row["schema_valid"] and row["root_cause_hit"] and row["safety_loto_hit"]
    assert row["spare_hit"] and row["correct"] is True


def test_score_one_missing_spare_fails():
    diagnosis = make_diagnosis()
    label = {"key_entities": ["ERR04"], "expected_doc": "doc#1",
             "expected_spare_part_no": "SP-INV-IGBT-03"}
    row = score_one(label, {"diagnosis": diagnosis}, {"rag_hits": HITS})
    assert row["spare_hit"] is False and row["correct"] is False


def test_aggregate_metrics():
    diagnosis = make_diagnosis()
    label = {"key_entities": ["ERR04"], "expected_doc": "doc#1"}
    row = score_one(label, {"diagnosis": diagnosis},
                    {"rag_hits": HITS, "review_required": True})
    row.update({"latency_ms": 100.0, "tokens_total": 1000, "cost_cny": 0.01})
    agg = aggregate([row])
    assert agg["count"] == 1 and agg["accuracy"] == 1.0
    assert agg["schema_compliance"] == 1.0
