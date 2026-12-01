# -*- coding: utf-8 -*-
"""任务3：知识抽取与 14 字段标准化测试。"""
from __future__ import annotations

from wo031.common.config import CONFIG
from wo031.extract.extractor import KnowledgeExtractor
from wo031.extract.schema import KnowledgeItem


def test_case_extraction_covers_five_categories(artifacts):
    items = KnowledgeExtractor().run()
    cases = [i for i in items if i.doc_type == "fault_case"]
    assert len(cases) == 50
    categories = {c.category for c in cases}
    assert len(categories) == 5
    for case in cases:
        assert case.fault_symptom and case.root_cause and case.repair_action
        assert case.source_document.endswith("50个故障案例库.md")
        assert case.source_page == 1
        assert case.safety_requirement


def test_missing_fields_are_null_not_fabricated(artifacts):
    cases = [i for i in KnowledgeExtractor().run() if i.doc_type == "fault_case"]
    assert any(c.device_id is None for c in cases)
    assert all(c.device_id in (None, "") for c in cases)  # 通用案例不得编造设备编号
    assert all(not c.needs_review or c.review_reasons for c in cases)


def test_err04_topic_fields(artifacts):
    topics = [i for i in KnowledgeExtractor().run() if i.doc_type == "topic"]
    assert len(topics) == 1
    topic = topics[0]
    assert topic.fault_code == "ERR04"
    assert topic.device_id == "EQ-PORT-CRANE-03"
    assert topic.device_model and topic.device_model.startswith("MD")
    assert "SP-INV-IGBT-03" in topic.spare_part_nos
    assert "残压" in topic.safety_requirement or "停电" in topic.safety_requirement
    assert len(topic.inspection_steps) >= 5
    assert topic.root_cause_candidates


def test_validate_marks_low_confidence_field():
    item = KnowledgeItem(
        item_id="X", doc_id="D", doc_type="fault_case", category="电机", system="电机",
        title="t", content="c", fault_code="ERR04", fault_symptom="现象",
        field_confidence={"spare_part_no": 0.5},
    )
    item.validate()
    assert item.needs_review is True
    assert any("spare_part_no" in r for r in item.review_reasons)
    assert "device_id" in item.missing_fields
