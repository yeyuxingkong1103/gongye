# -*- coding: utf-8 -*-
"""任务3：Pandas + 正则清洗与前后对照测试。"""
from __future__ import annotations

from wo031.extract.cleaner import KnowledgeCleaner


def _row(item_id: str, title: str, symptom: str, **extra):
    base = {
        "item_id": item_id, "doc_id": "DOC-1", "title": title,
        "fault_symptom": symptom, "content": "内容", "source_document": "x.md",
        "source_section": "s", "source_page": 1,
    }
    base.update(extra)
    return base


def test_control_chars_and_duplicates_removed():
    rows = [
        _row("A", " 电机 跳闸 ", " 启动\x00 立即 跳闸 "),
        _row("B", "电机 跳闸", "启动 立即 跳闸"),          # 清洗后与 A 重复
        _row("C", "", "空标题"),                            # 空标题应删除
        _row("D", "正常案例", "运行正常", fault_code="ERR04"),
    ]
    result = KnowledgeCleaner().clean(rows)
    assert result["report"]["before_rows"] == 4
    assert result["report"]["after_rows"] == 2
    assert result["report"]["removed_rows"] == 2
    assert result["report"]["changed_cells"] >= 1
    assert result["report"]["change_samples"]
    titles = [r["title"] for r in result["items"]]
    assert titles == ["电机 跳闸", "正常案例"]


def test_null_values_preserved_for_missing_fields():
    result = KnowledgeCleaner().clean([_row("E", "案例", "现象")])
    assert result["items"][0]["fault_code"] is None
    assert result["report"]["sample_before"] and result["report"]["sample_after"]
