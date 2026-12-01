# -*- coding: utf-8 -*-
"""任务4：维修反馈、专家审核与诊断一致性标记。"""
from __future__ import annotations

import pytest

from wo034.common.errors import PermissionDenied, StateTransitionError, ValidationError

from helpers import build_feedback, prepare_in_repair


def test_submit_feedback_success(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    result = runtime.feedback.submit(data["workorder_id"], build_feedback(wo),
                                     data["technician"])
    assert result["status"] == "待审核"
    assert result["mismatch"] is False
    feedback = runtime.feedback.get_feedback(data["workorder_id"])
    assert feedback["expert_review"]["status"] == "PENDING"
    assert feedback["photos"]


def test_only_assigned_technician_can_submit(runtime, supervisor, diagnosis_g120):
    from wo034.common.rbac import Actor

    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    other = Actor("T-1001", "张工", "technician", "华东", ["低压电工证"])
    with pytest.raises(PermissionDenied):
        runtime.feedback.submit(data["workorder_id"],
                                build_feedback(runtime.store.mysql.get(data["workorder_id"])),
                                other)


def test_feedback_validation_rejects_empty_steps(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    feedback = build_feedback(wo, steps=[])
    with pytest.raises(ValidationError):
        runtime.feedback.submit(data["workorder_id"], feedback, data["technician"])


def test_feedback_validation_rejects_bad_photo(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    feedback = build_feedback(wo)
    feedback["photos"] = ["data/uploads/evil.exe"]
    with pytest.raises(ValidationError) as exc:
        runtime.feedback.submit(data["workorder_id"], feedback, data["technician"])
    assert "照片格式" in str(exc.value.details)


def test_feedback_requires_repair_status(runtime, supervisor, diagnosis_g120):
    from helpers import prepare_dispatched

    data = prepare_dispatched(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    with pytest.raises(StateTransitionError):
        runtime.feedback.submit(data["workorder_id"], build_feedback(wo),
                                data["technician"] if "technician" in data else
                                runtime.actors()["technician"])


def test_mismatch_marked_when_root_cause_differs(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    feedback = build_feedback(wo, root_cause="PLC 通讯模块故障导致停机")
    result = runtime.feedback.submit(data["workorder_id"], feedback, data["technician"])
    assert result["mismatch"] is True
    detail = runtime.feedback.get_feedback(data["workorder_id"])
    assert "不一致" in detail["diagnosis_consistency"]["reason"]


def test_expert_review_pass_closes_workorder(runtime, supervisor, expert, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    runtime.feedback.submit(data["workorder_id"], build_feedback(wo), data["technician"])
    result = runtime.feedback.review(data["workorder_id"], "PASS", expert, "记录完整")
    assert result["status"] == "已关闭"
    assert result["knowledge_eligible"] is True
    assert result["review"]["reviewer"] == expert.user_id


def test_expert_supplement_keeps_pending(runtime, supervisor, expert, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    runtime.feedback.submit(data["workorder_id"], build_feedback(wo), data["technician"])
    result = runtime.feedback.review(data["workorder_id"], "SUPPLEMENT", expert,
                                     "请补充绝缘测试报告")
    assert result["status"] == "待审核"
    assert result["review"]["status"] == "SUPPLEMENT"


def test_expert_return_moves_to_returned(runtime, supervisor, expert, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    runtime.feedback.submit(data["workorder_id"], build_feedback(wo), data["technician"])
    result = runtime.feedback.review(data["workorder_id"], "RETURN", expert, "步骤缺失")
    assert result["status"] == "已退回"
    assert result["knowledge_eligible"] is False


def test_technician_cannot_review(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    runtime.feedback.submit(data["workorder_id"], build_feedback(wo), data["technician"])
    with pytest.raises(PermissionDenied):
        runtime.feedback.review(data["workorder_id"], "PASS", data["technician"], "")


def test_unapproved_cannot_enter_knowledge(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    runtime.feedback.submit(data["workorder_id"], build_feedback(wo), data["technician"])
    result = runtime.knowledge.ingest(data["workorder_id"], runtime.actors()["expert"])
    assert result["status"] == "REJECTED"
    assert "未经审核" in result["reason"]
    assert runtime.knowledge.exceptions()
