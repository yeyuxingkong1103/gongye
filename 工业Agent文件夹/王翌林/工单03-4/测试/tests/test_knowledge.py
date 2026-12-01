# -*- coding: utf-8 -*-
"""任务5：知识沉淀、去重、校验、版本快照、回归与回滚。"""
from __future__ import annotations

import copy

from wo034.knowledge.distiller import CaseDistiller

from helpers import build_feedback, prepare_in_repair


def test_distiller_completeness_check(diagnosis_g120):
    from wo034.common.utils import json_read
    from wo034.common.config import CONFIG

    # 用一个已存在的工单结构构造案例，验证缺字段时校验失败
    workorder = {"payload": json_read(CONFIG.DIAGNOSIS_SAMPLE)}
    feedback = build_feedback(workorder)
    feedback["repair_record"]["actual_steps"] = ["仅一步"]
    case = CaseDistiller().build({"payload": {**workorder["payload"],
                                             "workorder_id": "WO-TEST-1"}},
                                feedback, "v0.1.1", "abc1234")
    ok, errors = CaseDistiller().validate(case)
    assert ok is False
    assert any("measures" in item for item in errors)


def test_closed_loop_publishes_case(runtime, loop, diagnosis_g120):
    result = loop.run(diagnosis_g120, commit_sha="abc1234")
    assert result["final_status"] == "已关闭"
    assert result["knowledge"]["status"] == "PUBLISHED"
    case = result["knowledge"]["case"]
    assert case["commit_sha"] == "abc1234"
    assert case["version"] == "v0.1.1"
    assert runtime.knowledge.vector.stats()["cases"] == 4
    assert runtime.knowledge.graph.stats()["nodes"] > 10
    assert len(runtime.knowledge.golden.samples()) == 4
    assert result["knowledge"]["regression"]["hit_at_3"] >= 0.8
    wo = runtime.store.mysql.get(result["workorder_id"])
    assert wo["payload"]["knowledge"]["status"] == "PUBLISHED"
    assert runtime.store.mongo.find("knowledge_cases",
                                    {"workorder_id": result["workorder_id"]})


def test_duplicate_workorder_rejected(runtime, loop, diagnosis_g120):
    result = loop.run(diagnosis_g120)
    workorder_id = result["workorder_id"]
    second = runtime.knowledge.ingest(workorder_id, runtime.actors()["expert"])
    assert second["status"] == "REJECTED"
    assert "已沉淀" in second["reason"]
    assert runtime.knowledge.exceptions()


def test_rollback_after_publish(runtime, loop, diagnosis_g120):
    loop.run(diagnosis_g120)
    assert runtime.knowledge.current_version() == "v0.1.1"
    rolled = runtime.knowledge.rollback()
    assert rolled["status"] == "ROLLED_BACK"
    assert rolled["to"] == "v0.1.0"
    assert runtime.knowledge.current_version() == "v0.1.0"
    assert runtime.knowledge.vector.stats()["cases"] == 3
    assert runtime.knowledge.versions()[-1]["action"] == "rollback"


def test_regression_failure_auto_rollback(runtime, loop, diagnosis_g120, monkeypatch):
    def fail(_vector_store, top_k=3):
        return {"samples": 4, "hit_at_3": 0.25, "hit_at_1": 0.25,
                "threshold": 0.8, "passed": False, "details": []}

    monkeypatch.setattr(runtime.knowledge.golden, "evaluate", fail)
    result = loop.run(diagnosis_g120)
    assert result["knowledge"]["status"] == "ROLLED_BACK"
    assert runtime.knowledge.vector.stats()["cases"] == 3
    assert runtime.knowledge.current_version() == "v0.1.0"
    exceptions = runtime.knowledge.exceptions()
    assert any(item["reason_code"] == "REGRESSION_FAILED" for item in exceptions)
    assert runtime.knowledge.versions()[-1]["action"] == "rollback"


def test_not_approved_goes_to_exception_queue(runtime, supervisor, diagnosis_g120):
    data = prepare_in_repair(runtime, supervisor, diagnosis_g120)
    wo = runtime.store.mysql.get(data["workorder_id"])
    runtime.feedback.submit(data["workorder_id"], build_feedback(wo), data["technician"])
    result = runtime.knowledge.ingest(data["workorder_id"], runtime.actors()["expert"])
    assert result["status"] == "REJECTED"
    queue = runtime.knowledge.exceptions()
    assert queue and queue[-1]["status"] == "PENDING_REVIEW"


def test_version_registry_links_commit(runtime, loop, diagnosis_g120):
    loop.run(diagnosis_g120, commit_sha="deadbee")
    versions = runtime.knowledge.versions()
    ingest = [row for row in versions if row["action"] == "ingest"]
    assert ingest and ingest[-1]["commit_sha"] == "deadbee"
    assert ingest[-1]["parent"] == "v0.1.0"
    assert ingest[-1]["regression"] >= 0.8


def test_knowledge_search_returns_case(runtime, loop, diagnosis_g120):
    result = loop.run(diagnosis_g120)
    case_id = result["knowledge"]["case"]["case_id"]
    hits = runtime.knowledge.search("EQ-PORT-CRANE-03 ERR04 变频器 过流 电容", top_k=3)
    assert hits and hits[0]["case_id"] == case_id


def test_graph_links_fault_code_and_device(runtime, loop, diagnosis_g120):
    loop.run(diagnosis_g120)
    graph = runtime.knowledge.graph
    stats = graph.stats()
    assert stats["relations"]["HAS_CODE"] >= 4
    case_nodes = [n for n in graph.nodes.values() if n["type"] == "Case"]
    assert len(case_nodes) == 4


def test_case_schema_rejects_bad_version(runtime, loop, diagnosis_g120):
    loop.run(diagnosis_g120)
    case = copy.deepcopy(next(iter(runtime.knowledge.vector.cases.values()))["case"])
    case["version"] = "1.0"
    ok, errors = CaseDistiller().validate(case)
    assert ok is False
    assert any("version" in item for item in errors)
