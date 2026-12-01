# -*- coding: utf-8 -*-
"""任务1：工单 Schema、映射、生成、幂等与状态机。"""
from __future__ import annotations

import copy
import re

import pytest

from wo034.common.errors import StateTransitionError, WorkOrderBlocked
from wo034.common.utils import json_read
from wo034.common.config import CONFIG
from wo034.workorder.mapper import DiagnosisMapper, FIELD_MAP
from wo034.workorder.schema import WorkOrderSchema

from helpers import create_workorder


def test_schema_requires_six_elements():
    schema = WorkOrderSchema()
    payload = {"workorder_id": "WO-20261130-EAST_CHINA-0001"}
    missing = schema.missing_elements(payload)
    assert "fault_classification" in missing
    assert "evidence_sources" in missing
    assert len(missing) >= 6


def test_mapping_covers_required_fields(diagnosis_g120):
    mapped = DiagnosisMapper.map(diagnosis_g120, "华东")
    assert mapped["site_id"] == "华东"
    assert mapped["fault_classification"]["device_id"] == "EQ-PORT-CRANE-03"
    assert mapped["required_spares"][0]["stock_status"] == "PENDING_CHECK"
    assert mapped["estimated_hours_and_level"]["urgency_level"] == "P1"
    assert len(FIELD_MAP) >= 8


def test_guard_blocks_missing_evidence(runtime, supervisor, diagnosis_g120):
    diagnosis = copy.deepcopy(diagnosis_g120)
    diagnosis["evidence_sources"] = []
    with pytest.raises(WorkOrderBlocked) as exc:
        create_workorder(runtime, supervisor, diagnosis)
    reasons = " ".join(exc.value.details["reasons"])
    assert "证据缺失" in reasons
    assert runtime.store.mongo.count("workorder_blocked") >= 1


def test_guard_blocks_unsafe_first_step(runtime, supervisor, diagnosis_g120):
    diagnosis = copy.deepcopy(diagnosis_g120)
    diagnosis["repair_steps_with_safety"][0]["is_safety_warning"] = False
    diagnosis["repair_steps_with_safety"][0]["action"] = "直接拆开变频柜检查模块"
    with pytest.raises(WorkOrderBlocked) as exc:
        create_workorder(runtime, supervisor, diagnosis)
    assert "安全校验失败" in " ".join(exc.value.details["reasons"])


def test_guard_blocks_dirty_spare(runtime, supervisor, diagnosis_g120):
    diagnosis = copy.deepcopy(diagnosis_g120)
    diagnosis["required_spares"][0]["part_no"] = "IGBT-003"
    with pytest.raises(WorkOrderBlocked) as exc:
        create_workorder(runtime, supervisor, diagnosis)
    assert "备件编码非法" in " ".join(exc.value.details["reasons"])


def test_create_workorder_writes_three_layers(runtime, supervisor, diagnosis_g120):
    result = create_workorder(runtime, supervisor, diagnosis_g120)
    wo = result["workorder"]
    assert wo["status"] == "待创建"
    assert re.match(r"^WO-\d{8}-East_China-\d{4}$", wo["workorder_no"])
    assert wo["payload"]["confidence_score"] == 0.91
    assert len(wo["payload"]["repair_steps_with_safety"]) == 5
    assert runtime.store.mongo.find("workorder_docs",
                                    {"workorder_id": wo["workorder_id"]})
    history = runtime.store.mysql.status_history(wo["workorder_id"])
    assert history[0]["to_status"] == "待创建"
    assert runtime.store.mysql.list_events(wo["workorder_id"])


def test_idempotent_replay_does_not_duplicate(runtime, supervisor, diagnosis_g120):
    first = create_workorder(runtime, supervisor, diagnosis_g120)
    second = create_workorder(runtime, supervisor, diagnosis_g120)
    assert first["workorder"]["workorder_id"] == second["workorder"]["workorder_id"]
    assert second["idempotent_replay"] is True
    assert runtime.store.mysql.stats()["workorders"] == 1

    third = create_workorder(runtime, supervisor, diagnosis_g120, site_id="华东")
    assert third["workorder"]["workorder_id"] == first["workorder"]["workorder_id"]


def test_low_confidence_marks_senior_review(runtime, supervisor, diagnosis_g120):
    diagnosis = copy.deepcopy(diagnosis_g120)
    diagnosis["confidence_score"] = 0.52
    result = create_workorder(runtime, supervisor, diagnosis)
    assert result["requires_senior_review"] is True
    assert result["workorder"]["payload"]["audit"]["requires_senior_review"] is True


def test_state_machine_rejects_illegal_action(runtime, supervisor, diagnosis_g120):
    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    with pytest.raises(StateTransitionError):
        runtime.workorders.transition(wo["workorder_id"], "approve", supervisor)
    submitted = runtime.workorders.submit_for_approval(wo["workorder_id"], supervisor)
    assert submitted["to_status"] == "待审批"
    with pytest.raises(StateTransitionError):
        runtime.workorders.transition(wo["workorder_id"], "start", supervisor)


def test_modify_records_before_and_after(runtime, supervisor, diagnosis_g120):
    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    level = copy.deepcopy(wo["payload"]["estimated_hours_and_level"])
    level["estimated_hours"] = 4.0
    result = runtime.workorders.modify(wo["workorder_id"],
                                       {"estimated_hours_and_level": level},
                                       supervisor, "现场复核后调整工时")
    assert result["workorder"]["estimated_hours"] == 4.0
    logs = runtime.store.mysql.status_history(wo["workorder_id"])
    modify_log = [row for row in logs if row["action"] == "modify"]
    assert modify_log and modify_log[-1]["payload_json"].find("before") >= 0
    assert result["modified"] == ["estimated_hours_and_level"]


def test_cancel_terminal(runtime, supervisor, diagnosis_g120):
    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    canceled = runtime.workorders.cancel(wo["workorder_id"], supervisor, "误报取消")
    assert canceled["to_status"] == "已取消"
    with pytest.raises(StateTransitionError):
        runtime.workorders.cancel(wo["workorder_id"], supervisor)


def test_workorder_schema_file_validates_real_workorder(runtime, supervisor, diagnosis_g120):
    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    ok, errors = WorkOrderSchema().validate(wo["payload"])
    assert ok, errors
    assert json_read(CONFIG.WORKORDER_SCHEMA)["title"].startswith("工业维修工单")
