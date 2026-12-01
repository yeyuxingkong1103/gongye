# -*- coding: utf-8 -*-
from pathlib import Path
from src.safety import check, LOTO_STEPS
from src.confidence import score
from src.schema import DiagnosisResult, Evidence, Candidate
from src.integration import run_case
from src.acceptance import check_veto

KB = Path(__file__).resolve().parents[1] / "data" / "knowledge_base"


def test_loto_blocks_when_missing():
    r = check({"high_voltage": True, "done": ["停电", "验电"]})
    assert not r["pass"]
    assert "放电" in r["todo"]


def test_loto_pass_all_steps():
    assert check({"high_voltage": True, "done": LOTO_STEPS})["pass"]


def test_confidence_threshold():
    ev = [Evidence(kind=k, ref="r", content="c", score=0.8) for k in ["retrieval", "tool", "case"]]
    cands = [Candidate(fault_code="ERR04", cause="IGBT", confidence=0.8)]
    s, human = score(ev, cands, 1, 1)
    assert s >= 0.65 and not human


def test_schema_requires_two_evidence():
    try:
        DiagnosisResult(session_id="s", asset_id="a", symptom="x", candidates=[],
                        evidence=[], need_human=True, safety_checks=[], next_action="n", confidence=0.1)
    except Exception:
        return
    raise AssertionError("should reject empty evidence")


def test_e2e_case():
    case = run_case(KB)
    assert len(case["trace"]) >= 15
    assert check_veto(case)["pass"]
