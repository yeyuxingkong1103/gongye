# -*- coding: utf-8 -*-
import json

import pytest

from indus_agent.common.config import CONFIG
from indus_agent.knowledge.drawing import DrawingEvaluator, SvgSymbolRecognizer
from indus_agent.knowledge.inventory import AssetInventory


def test_drawing_recognition_accuracy():
    svg = CONFIG.RAW_DIR / "drawings" / "port_crane_main_hoist.svg"
    gt = CONFIG.TEST_DATA_DIR / "drawing_label.json"
    if not svg.exists():
        pytest.skip("图纸样本未生成")
    result = SvgSymbolRecognizer().recognize(svg)
    ev = DrawingEvaluator(gt).evaluate(result)
    assert ev["total"] == 40
    assert ev["accuracy"] >= 0.95
    assert result["review_queue"] == ["Z1"]


def test_asset_inventory_covers_all_docs():
    manifest_path = CONFIG.STORE_DIR / "asset_manifest.json"
    if not manifest_path.exists():
        pytest.skip("尚未执行 build_all.py")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["doc_count"] >= 17
    assert len(manifest["categories"]) >= 8
    assert all(a["sha256"] for a in manifest["assets"])
    assert AssetInventory().commit_sha


def test_knowledge_items_have_evidences():
    path = CONFIG.INDEX_DIR / "knowledge_items.jsonl"
    if not path.exists():
        pytest.skip("尚未执行 build_all.py")
    items = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(items) > 50
    err04 = [i for i in items if "ERR04" in i.get("fault_codes", [])]
    assert err04 and err04[0]["inspection_steps"]
