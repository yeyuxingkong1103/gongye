# -*- coding: utf-8 -*-
"""任务3：资质硬过滤、加权评分、HITL 审批、RBAC 与状态流转。"""
from __future__ import annotations

import copy

import pytest

from wo034.common.errors import PermissionDenied, WorkOrderBlocked
from wo034.workorder.constants import STATUS_DISPATCHED

from helpers import create_workorder, prepare_until_approval


def test_hard_filter_excludes_unqualified(runtime, supervisor, diagnosis_g120):
    data = prepare_until_approval(runtime, supervisor, diagnosis_g120)
    recommend = data["recommend"]
    assert recommend["blocked"] is False
    recs = recommend["recommendations"]
    excluded = {item["technician_id"]: " ".join(item["reasons"])
                for item in recommend["excluded"]}
    assert "T-1001" in excluded and "高压电工证" in excluded["T-1001"]
    assert "T-1005" in excluded and "排班" in excluded["T-1005"]
    assert all(item["cert_ok"] for item in recs)
    assert recommend["dispatch"]["recommended_technician_id"] == "T-1003"


def test_score_formula_and_weights(runtime, supervisor, diagnosis_g120):
    data = prepare_until_approval(runtime, supervisor, diagnosis_g120)
    rec = data["recommend"]["recommendations"][0]
    assert set(rec["breakdown"]) == {"S_skill", "E_experience", "W_workload", "L_location"}
    weights = data["recommend"]["dispatch"]["weights"]
    expected = (0.4 * rec["breakdown"]["S_skill"] + 0.3 * rec["breakdown"]["E_experience"]
                + 0.2 * rec["breakdown"]["W_workload"] + 0.1 * rec["breakdown"]["L_location"])
    assert abs(expected - rec["score"]) < 1e-3
    assert abs(weights["skill"] - 0.4) < 1e-9


def test_approval_required_before_dispatch(runtime, supervisor, diagnosis_g120):
    from wo034.common.errors import ApprovalRequired

    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    with pytest.raises(ApprovalRequired):
        runtime.dispatch.approve_and_dispatch(wo["workorder_id"], "AP-NOT-EXIST",
                                              supervisor, "T-1003")


def test_supervisor_approve_and_dispatch(runtime, supervisor, diagnosis_g120):
    data = prepare_until_approval(runtime, supervisor, diagnosis_g120)
    result = runtime.dispatch.approve_and_dispatch(
        data["workorder_id"], data["recommend"]["approval"]["approval_id"],
        supervisor, "T-1003", "同意派工")
    assert result["workorder"]["status"] == STATUS_DISPATCHED
    assert result["eam"]["eam_workorder_no"].startswith("EAM-WO-")
    assert result["dispatch"]["assigned_technician_id"] == "T-1003"
    assert result["approval"]["status"] == "APPROVED"
    assert result["approval"]["approver"] == supervisor.user_id
    assert result["token"]["token"].startswith("AT-")
    assert runtime.store.redis.queue_len("dispatch_queue") >= 1
    events = [e["event_type"] for e in runtime.store.mysql.list_events(data["workorder_id"])]
    assert "workorder.dispatched" in events and "workorder.approved" in events


def test_cannot_dispatch_unqualified_technician(runtime, supervisor, diagnosis_g120):
    data = prepare_until_approval(runtime, supervisor, diagnosis_g120)
    with pytest.raises(PermissionDenied):
        runtime.dispatch.approve_and_dispatch(
            data["workorder_id"], data["recommend"]["approval"]["approval_id"],
            supervisor, "T-1001", "越权指定")
    assert runtime.store.mysql.get(data["workorder_id"])["status"] == "待审批"


def test_low_privilege_cannot_dispatch(runtime, technician, diagnosis_g120):
    data = prepare_until_approval(runtime, runtime.actors()["supervisor"], diagnosis_g120)
    with pytest.raises(PermissionDenied):
        runtime.dispatch.recommend(data["workorder_id"], technician)
    alerts = runtime.rbac.alerts()
    assert any("无权限 workorder.dispatch" in " ".join(a["reasons"]) for a in alerts)


def test_low_privilege_cannot_create(runtime, technician, diagnosis_g120):
    with pytest.raises(PermissionDenied):
        create_workorder(runtime, technician, diagnosis_g120)
    assert runtime.rbac.alerts()


def test_low_confidence_blocks_dispatch(runtime, supervisor, diagnosis_g120):
    diagnosis = copy.deepcopy(diagnosis_g120)
    diagnosis["confidence_score"] = 0.55
    created = create_workorder(runtime, supervisor, diagnosis)
    import asyncio

    spare = asyncio.run(runtime.erp_tool.query_for_workorder(
        created["workorder"], supervisor.user_id))
    runtime.workorders.fill_spare_result(created["workorder"]["workorder_id"],
                                         spare["results"], spare["transfer_drafts"],
                                         supervisor)
    recommend = runtime.dispatch.recommend(created["workorder"]["workorder_id"], supervisor)
    assert recommend["blocked"] is True
    assert any("置信度" in reason for reason in recommend["block_reasons"])
    assert recommend["approval"] is None


def test_shortage_blocks_dispatch(runtime, supervisor, diagnosis_shortage):
    data = prepare_until_approval(runtime, supervisor, diagnosis_shortage)
    assert data["recommend"]["blocked"] is True
    assert any("本地缺件" in reason for reason in data["recommend"]["block_reasons"])


def test_reject_dispatch_moves_to_returned(runtime, supervisor, diagnosis_g120):
    data = prepare_until_approval(runtime, supervisor, diagnosis_g120)
    result = runtime.dispatch.reject_dispatch(
        data["workorder_id"], data["recommend"]["approval"]["approval_id"],
        supervisor, "备件到货后再派")
    assert result["approval"]["status"] == "REJECTED"
    assert result["transition"]["to_status"] == "已退回"


def test_missing_inventory_check_blocks_recommend(runtime, supervisor, diagnosis_g120):
    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    recommend = runtime.dispatch.recommend(wo["workorder_id"], supervisor)
    assert recommend["blocked"] is True
    assert any("ERP 库存查询" in reason for reason in recommend["block_reasons"])


def test_no_qualified_technician_raises(runtime, supervisor, diagnosis_g120):
    data = prepare_until_approval(runtime, supervisor, diagnosis_g120)
    runtime.dispatch.client.backend.technicians = [
        t for t in runtime.dispatch.client.backend.technicians
        if t["technician_id"] not in {"T-1003", "T-1004", "T-1005"}]
    with pytest.raises(WorkOrderBlocked):
        runtime.dispatch.recommend(data["workorder_id"], supervisor)
