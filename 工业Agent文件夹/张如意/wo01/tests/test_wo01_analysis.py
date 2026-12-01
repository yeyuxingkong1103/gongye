"""工单01 测试：资产盘点真实、案例统计、接口契约、母胎口径诚实性。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wo01.src.analysis import (build_all, asset_inventory, fault_case_stats,
                               interfaces, blackhole_dict, mermaid_diagrams)


def test_asset_inventory_real():
    r = asset_inventory()
    assert r["total_docs"] == 17
    assert r["total_categories"] == 8
    assert all(f["sha256_12"] for cat in r["categories"].values() for f in cat["files"])


def test_fault_cases_50():
    r = fault_case_stats()
    assert r["total_cases"] == 50
    assert all(len(v) == 10 for v in r["groups"].values())


def test_err_codes_absent_honesty():
    r = fault_case_stats()
    assert all(v == 0 for v in r["err_codes_present"].values())


def test_interfaces_contract():
    i = interfaces()
    assert "getValue/{xid}" in i["SCADA"]["endpoints"][0]["path"]
    assert len(i["EAM"]["six_elements"]) == 6
    assert "0.75" in i["EAM"]["route_rule"]


def test_blackhole_and_diagrams():
    assert len(blackhole_dict()) == 4
    d = mermaid_diagrams()
    assert "flowchart" in d["business_swimlane"]
    assert "flowchart" in d["agent_arch"]


def test_build_all_writes_artifact():
    r = build_all()
    assert r["asset_inventory"]["total_docs"] == 17
    assert Path("data/artifacts/wo01_analysis.json").exists()
