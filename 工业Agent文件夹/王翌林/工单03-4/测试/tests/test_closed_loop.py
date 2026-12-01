# -*- coding: utf-8 -*-
"""端到端业务闭环：成功链路、缺件阻断、ERP 异常阻断。"""
from __future__ import annotations


def test_closed_loop_success(runtime, loop, diagnosis_g120):
    result = loop.run(diagnosis_g120, commit_sha="c0ffee1")
    steps = [step["step"] for step in result["steps"]]
    assert steps == ["create_workorder", "erp_inventory", "dispatch_recommend",
                     "eam_dispatch", "start_repair", "feedback", "expert_review",
                     "knowledge_ingest"]
    assert result["closed"] is True
    assert result["final_status"] == "已关闭"
    transitions = {row["action"] for row in result["status_history"]}
    history = [row["to_status"] for row in result["status_history"]
               if row["action"] in {"create", "submit", "approve", "start",
                                    "submit_feedback", "close"}]
    assert history == ["待创建", "待审批", "已派工", "维修中", "待审核", "已关闭"]
    assert "approval_request:create_and_dispatch" in transitions
    assert result["knowledge"]["regression"]["hit_at_3"] >= 0.8
    assert result["events"] >= 8


def test_closed_loop_shortage_blocks(runtime, loop, diagnosis_shortage):
    result = loop.run(diagnosis_shortage)
    assert result["blocked"] is True
    assert result["transfer_drafts"]
    assert result["final_status"] == "待创建"
    assert result["steps"][1]["status"] == "BLOCKED"
    assert runtime.dispatch.metrics()["approval_total"] == 0


def test_closed_loop_erp_timeout_blocks(runtime, loop, diagnosis_g120):
    runtime.erp_backend.error_mode = "timeout"
    runtime.erp_client.timeout_s = 0.05
    runtime.erp_client.retries = 0
    result = loop.run(diagnosis_g120)
    assert result["blocked"] is True
    assert result["steps"][1]["summary"]["unknown"]


def test_closed_loop_technician_feedback_has_mismatch_flag(runtime, loop, diagnosis_g120):
    from helpers import build_feedback
    from wo034.common.utils import json_read
    from wo034.common.config import CONFIG

    diagnosis = json_read(CONFIG.CONFIG_DIR / "mock" / "diagnosis_g120.json")
    result = loop.run(diagnosis, feedback=build_feedback(
        {"payload": {"workorder_id": "WO-DEMO-0001",
                     "fault_classification": diagnosis["fault_classification"],
                     "required_spares": diagnosis["required_spares"],
                     "estimated_hours_and_level": diagnosis["estimated_hours_and_level"]}},
        root_cause="PLC 通讯模块故障"))
    assert result["steps"][5]["mismatch"] is True
    assert result["knowledge"]["case"]["diagnosis_mismatch"] is True
