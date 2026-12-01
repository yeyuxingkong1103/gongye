# -*- coding: utf-8 -*-
from conftest import sample_diagnosis

from indus_agent.common.config import CONFIG
from indus_agent.workorder.dispatch import Dispatcher
from indus_agent.workorder.eam import WorkOrderManager


def _manager(tmp_path, monkeypatch):
    monkeypatch.setattr(CONFIG, "STORE_DIR", tmp_path)
    monkeypatch.setattr(CONFIG, "SNAPSHOT_DIR", tmp_path / "snapshots")
    return WorkOrderManager()


def test_create_and_idempotent(tmp_path, monkeypatch):
    wo = _manager(tmp_path, monkeypatch)
    d = sample_diagnosis()
    a = wo.create_workorder(d, "technician")
    b = wo.create_workorder(d, "technician")
    assert a["workorder_id"].startswith("WO-")
    assert a["status"] == "PENDING_APPROVAL"
    assert b.get("idempotent_replay") is True
    assert len(wo.list()) == 1


def test_no_evidence_blocked(tmp_path, monkeypatch):
    wo = _manager(tmp_path, monkeypatch)
    d = sample_diagnosis()
    d["evidence_sources"] = [{"source": "", "data_status": "KNOWLEDGE"}]
    r = wo.create_workorder(d, "technician")
    assert r["created"] is False


def test_low_confidence_review(tmp_path, monkeypatch):
    wo = _manager(tmp_path, monkeypatch)
    d = sample_diagnosis(0.5)
    r = wo.create_workorder(d, "technician")
    assert r["status"] == "REVIEW"


def test_dispatch_hard_filter(tmp_path, monkeypatch):
    wo = _manager(tmp_path, monkeypatch)
    d = sample_diagnosis()
    created = wo.create_workorder(d, "technician")
    rec = wo.recommend_dispatch(created["workorder_id"], Dispatcher())
    ids = [r["technician_id"] for r in rec["recommendations"]]
    assert "T-1005" not in ids                       # 无高压证
    assert all("高压电工证" in r["certificates"] for r in rec["recommendations"])
    bad = wo.approve_and_assign(created["workorder_id"], "王主管", "T-1005")
    assert bad["ok"] is False
    good = wo.approve_and_assign(created["workorder_id"], "王主管", ids[0])
    assert good["ok"] is True and good["status"] == "ASSIGNED"


def test_unauthorized_dispatch(tmp_path, monkeypatch):
    wo = _manager(tmp_path, monkeypatch)
    created = wo.create_workorder(sample_diagnosis(), "technician")
    wo.recommend_dispatch(created["workorder_id"], Dispatcher())
    ids = [r["technician_id"] for r in wo.get(created["workorder_id"])["assignment"]["recommendations"]]
    r = wo.approve_and_assign(created["workorder_id"], "普通技师", ids[0], role="technician")
    assert r["ok"] is False and r.get("unauthorized")
