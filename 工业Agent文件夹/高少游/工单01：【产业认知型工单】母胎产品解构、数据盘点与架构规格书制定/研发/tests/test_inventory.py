# -*- coding: utf-8 -*-
from pathlib import Path
from src.asset_inventory import synth_assets, criticality_score, build_inventory
from src.contracts import validate_point, normalize_asset_id, sample_points, validate_batch
from src.roi import three_scenarios

KB = Path(__file__).resolve().parents[1] / "data" / "knowledge_base"


def test_assets_count_and_criticality():
    assets = synth_assets()
    assert len(assets) == 312
    assert sum(1 for a in assets if a["criticality"] == "A") == 38


def test_doc_inventory():
    inv = build_inventory(KB)
    assert inv["docs"]["doc_count"] == 17
    assert inv["docs"]["case_count"] == 50


def test_contract_validation():
    assert validate_point({"asset_id": "EQ-PORT-CRANE-03", "point_code": "UDC-1",
                           "ts": "2026-11-27T08:00:00+08:00", "value": 486,
                           "unit": "V", "range": [0, 600], "quality": "GOOD"})["ok"]
    assert not validate_point({"asset_id": "x", "point_code": "p"})["ok"]


def test_sample_batch_integrity():
    r = validate_batch(sample_points())
    assert r["invalid"] >= 3
    assert r["integrity"] >= 95


def test_asset_alias():
    assert normalize_asset_id("门机3号") == "EQ-PORT-CRANE-03"
    assert normalize_asset_id("EQ-PORT-CRANE-03") == "EQ-PORT-CRANE-03"


def test_roi_order():
    roi = three_scenarios()
    assert roi["conservative"]["total"] < roi["base"]["total"] < roi["optimistic"]["total"]
    assert roi["conservative"]["total"] >= 800
