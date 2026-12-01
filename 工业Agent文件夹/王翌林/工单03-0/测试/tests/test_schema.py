# -*- coding: utf-8 -*-
from conftest import sample_diagnosis

from indus_agent.common.schema import validate


def test_valid_diagnosis_passes():
    ok, errors = validate(sample_diagnosis(), "six_elements")
    assert ok, errors


def test_low_confidence_must_manual_review():
    payload = sample_diagnosis(0.5)
    payload["dispatch"]["strategy"] = "auto"   # 低置信度却尝试自动派工 → 必须被拒绝
    ok, errors = validate(payload, "six_elements")
    assert not ok and any("manual_review" in e for e in errors)


def test_first_step_must_be_safety():
    payload = sample_diagnosis()
    payload["repair_steps_with_safety"][0]["is_safety_warning"] = False
    ok, errors = validate(payload, "six_elements")
    assert not ok and any("is_safety_warning" in e for e in errors)


def test_empty_evidence_rejected():
    payload = sample_diagnosis()
    payload["evidence_sources"] = []
    ok, _ = validate(payload, "six_elements")
    assert not ok


def test_bad_part_no_rejected():
    payload = sample_diagnosis()
    payload["required_spares"][0]["part_no"] = "IGBT-03"
    ok, _ = validate(payload, "six_elements")
    assert not ok
