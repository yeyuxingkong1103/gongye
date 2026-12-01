# -*- coding: utf-8 -*-
"""State / 配置 / 工具 / JSON Schema 强制约束的单元测试。"""
from __future__ import annotations

import copy

from conftest import make_diagnosis

from wo033.agent.state import INITIAL_DEFAULTS, new_state
from wo033.common.config import CONFIG, load_agent_config, load_yaml, prompt_info, schema_info
from wo033.common.schema_guard import ConstrainedBuilder, SchemaGuard, SchemaValidationError
from wo033.common.utils import clamp, count_tokens, extract_json, percentile, truncate


# ---------------- State ----------------
def test_new_state_defaults():
    state = new_state()
    assert state["max_steps"] == 20
    assert state["max_tool_calls"] == 15
    assert state["final_status"] == "RUNNING"
    assert state["steps"] == 0 and state["tool_calls"] == 0


def test_new_state_overrides_and_budget_clamp():
    state = new_state(session_id="S1", max_steps=5, device_id="EQ-X")
    assert state["session_id"] == "S1" and state["device_id"] == "EQ-X"
    assert state["max_steps"] == 5


def test_new_state_does_not_share_mutable_defaults():
    a, b = new_state(), new_state()
    a["injections"].append({"rule_id": "X"})
    assert b["injections"] == []
    assert INITIAL_DEFAULTS["injections"] == []


# ---------------- 配置 ----------------
def test_agent_config_version_is_content_hash():
    cfg = load_agent_config("single")
    assert cfg["config_version"].startswith("wo033-single-")
    assert cfg["config_version"] == load_agent_config("single")["config_version"]
    assert cfg["max_steps"] == 20 and cfg["max_tool_calls"] == 15
    assert cfg["confidence_threshold"] == 0.75


def test_multi_config_has_max_handoffs_and_agents():
    cfg = load_agent_config("multi")
    assert cfg["max_handoffs"] == 8
    assert "supervisor" in cfg and cfg.get("agents")


def test_prompt_info_tracks_version_and_sha1():
    info = prompt_info("v1")
    assert info["version"] == "diagnosis-prompt-v1"
    assert len(info["sha1"]) == 40
    assert (CONFIG.BASE_DIR / info["file"]).exists()
    assert info["text"]


def test_schema_info_sha1():
    info = schema_info()
    assert len(info["sha1"]) == 40
    assert info["file"].endswith("diagnosis_schema.json")


def test_scada_mock_scenarios_all_offline():
    cfg = load_yaml(CONFIG.CONFIG_DIR / "scada" / "scada_mock.yaml")
    assert {"err04_overheat", "normal", "stale", "bad_quality", "timeout"} <= set(cfg["scenarios"])
    assert cfg["mode"] == "MOCK"


# ---------------- 工具 ----------------
def test_extract_json_handles_fence_and_noise():
    assert extract_json('```json\n{"a": 1}\n```')["a"] == 1
    assert extract_json('说明：{"a": {"b": 2}} 结束')["a"]["b"] == 2
    assert extract_json("not json") is None


def test_count_tokens_and_truncate():
    assert count_tokens("变频器过温告警") > 0
    assert count_tokens("") == 0
    assert truncate("a" * 300, 10).endswith("…")
    assert truncate("  多  空格  ") == "多 空格"


def test_percentile_and_clamp():
    assert percentile([1, 2, 3, 4], 50) in (2, 3)
    assert percentile([], 95) == 0.0
    assert clamp(1.5) == 1.0 and clamp(-0.2) == 0.0 and clamp(0.5) == 0.5


# ---------------- Schema ----------------
def test_schema_valid_diagnosis(diagnosis):
    guard = SchemaGuard()
    ok, errors = guard.validate(diagnosis)
    assert ok, errors


def test_schema_missing_field_rejected(diagnosis):
    guard = SchemaGuard()
    payload = copy.deepcopy(diagnosis)
    payload.pop("confidence_score")
    ok, errors = guard.validate(payload)
    assert not ok and any("confidence_score" in e for e in errors)
    assert "confidence_score" in guard.missing_fields(payload)


def test_schema_enforce_fills_defaults(diagnosis):
    guard = SchemaGuard()
    payload = copy.deepcopy(diagnosis)
    payload.pop("required_spares")
    repaired = guard.enforce(payload, diagnosis)
    assert repaired["required_spares"] == []
    ok, errors = guard.validate(repaired)
    assert ok, errors


def test_schema_enforce_parses_json_string(diagnosis):
    import json

    guard = SchemaGuard()
    repaired = guard.enforce(json.dumps(diagnosis, ensure_ascii=False), diagnosis)
    assert guard.validate(repaired)[0]


def test_schema_enforce_unrecoverable_raises():
    guard = SchemaGuard()
    with_errors = {"fault_classification": {"device_id": ""}}
    try:
        guard.enforce(with_errors, {})
    except SchemaValidationError:
        return
    raise AssertionError("非法结构应抛出 SchemaValidationError")


def test_constrained_builder_clamps_confidence_and_status():
    built = ConstrainedBuilder.build({
        "fault_classification": {"device_id": "EQ-1", "fault_type": "过热", "fault_code": "ERR04",
                                 "root_cause": [{"candidate": "风扇堵转", "status": "乱写状态",
                                                 "confidence": 3}]},
        "confidence_score": 1.7,
        "repair_steps_with_safety": [{"action": "检查风扇"}, {"action": "更换风扇"}],
    })
    assert built["confidence_score"] == 1.0
    assert built["fault_classification"]["root_cause"][0]["status"] == "待验证"
    assert [s["step_order"] for s in built["repair_steps_with_safety"]] == [1, 2]
    assert built["estimated_hours_and_level"]["urgency_level"] == "P2"


def test_schema_rejects_additional_properties(diagnosis):
    guard = SchemaGuard()
    payload = copy.deepcopy(diagnosis)
    payload["extra_field"] = 1
    ok, _ = guard.validate(payload)
    assert not ok


def test_make_diagnosis_helper_six_fields():
    payload = make_diagnosis()
    assert set(SchemaGuard.SIX_FIELDS) <= set(payload)
