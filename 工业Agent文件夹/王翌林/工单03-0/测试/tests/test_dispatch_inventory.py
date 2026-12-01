# -*- coding: utf-8 -*-
from indus_agent.workorder.dispatch import Dispatcher
from indus_agent.workorder.inventory import ErpClient


def test_erp_shortage_and_transfer_draft():
    erp = ErpClient()
    item = erp.query("SP-INV-IGBT-03", "华东")
    assert item["is_shortage"] is True
    assert item["stock_status"] == "OUT"
    assert item["cross_warehouse"]
    draft = erp.transfer_draft(item)
    assert draft["status"] == "DRAFT" and draft["requires_approval"] is True


def test_erp_unknown_part_not_assumed():
    erp = ErpClient()
    item = erp.query("SP-NOT-EXIST")
    assert item["stock_status"] == "UNKNOWN" and item["local_stock"] is None


def test_dispatch_excludes_unqualified():
    rec = Dispatcher().recommend("华东", ["高压电工证"], ["变频器维修"])
    assert rec["hard_filter_passed"]
    assert "T-1005" in {e["technician_id"] for e in rec["excluded"]}
    assert all("高压电工证" in r["certificates"] for r in rec["recommendations"])


def test_dispatch_low_risk_accepts_low_voltage():
    rec = Dispatcher().recommend("华东", ["低压电工证"], ["电机维修"])
    assert rec["recommendations"]
    assert all("低压电工证" in r["certificates"] for r in rec["recommendations"])
