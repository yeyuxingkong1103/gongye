# -*- coding: utf-8 -*-
"""任务2：图纸元器件识别与跨页表格多模态测试。"""
from __future__ import annotations

from wo031.common.config import CONFIG
from wo031.common.utils import json_read
from wo031.ingest.multimodal import MultimodalPipeline, SvgSymbolRecognizer


def test_drawing_components_and_accuracy(artifacts):
    result = MultimodalPipeline().run()
    drawing = result["drawing"]
    tags = {c["tag"] for c in drawing["components"]}
    for required in ("QF1", "KM1", "FR1", "U1", "PLC1"):
        assert required in tags
    assert drawing["component_count"] >= 40
    assert drawing["evaluation"]["accuracy"] >= 0.95
    assert drawing["evaluation"]["passed"] is True


def test_low_confidence_symbol_needs_review(artifacts):
    result = SvgSymbolRecognizer().recognize(
        __import__("pathlib").Path(
            "/home/dabaie/code/实训二/工单03-1/研发/资产/knowledge/故障库/图纸样本/port_crane_main_hoist.svg"
        )
    )
    z1 = next(c for c in result["components"] if c["tag"] == "Z1")
    assert z1["needs_review"] is True
    assert z1["type"] == "UNKNOWN"
    assert z1["position"]  # 识别结果保留原图坐标


def test_connections_and_summary(artifacts):
    result = MultimodalPipeline().run()
    assert any(edge["from"] == "QF1" and edge["to"] == "KM1" for edge in result["drawing"]["connections"])
    assert "QF1" in result["drawing"]["summary"]


def test_cross_page_table_and_safety(artifacts):
    result = MultimodalPipeline().run()["table"]
    assert result["row_count"] == 8
    assert result["cross_page_merged"] is True
    assert result["header_complete"] is True
    assert result["has_unit_column"] is True
    assert result["safety_attached"] is True
    assert json_read(CONFIG.INDEX_DIR / "multimodal_result.json")
