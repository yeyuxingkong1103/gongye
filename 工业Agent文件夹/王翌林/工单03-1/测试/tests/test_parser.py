# -*- coding: utf-8 -*-
"""任务1/2：结构化解析、跨页表格与安全框测试。"""
from __future__ import annotations

from wo031.common.config import CONFIG
from wo031.ingest.parser import DocumentParser


def _parse(rel: str, doc_id: str = "DOC-TEST"):
    parser = DocumentParser()
    return parser.parse(CONFIG.KNOWLEDGE_DIR / rel, doc_id, rel)


def test_cross_page_table_header_and_rows(artifacts):
    result = _parse("台账与票样/IGBT模块参数表_跨页样本.md")
    assert len(result["tables"]) == 1
    table = result["tables"][0]
    assert table["header"] == ["参数项", "符号", "额定值", "单位", "允许偏差"]
    assert table["row_count"] == 8
    assert table["page_start"] == 1 and table["page_end"] == 2
    assert table["header_complete"] is True


def test_loto_safety_block_not_split(artifacts):
    result = _parse("台账与票样/IGBT模块参数表_跨页样本.md")
    safety = " ".join(result["safety_blocks"])
    assert "残压" in safety and "放电" in safety and "LOTO" in safety


def test_structure_preserved_not_plain_text(artifacts):
    result = _parse("故障库/50个故障案例库.md")
    assert result["page_count"] >= 1
    assert len(result["sections"]) >= 40
    headings = [s["heading"] for s in result["sections"]]
    assert any("电机故障" in h for h in headings)
    assert result["char_count"] > 12000


def test_parsed_artifact_written(artifacts):
    parser = DocumentParser()
    result = parser.parse(CONFIG.KNOWLEDGE_DIR / "点检标准/日点检表.md", "DOC-PARSE-TEST", "日点检表.md")
    path = parser.save(result)
    assert path.exists()
    assert path.parent == CONFIG.PARSED_DIR
