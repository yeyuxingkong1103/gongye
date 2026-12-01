# -*- coding: utf-8 -*-
import pytest
from src.workorder import Store, WorkOrder, IllegalTransition, idem_key
from src.erp import query_stock
from src.review import risk_level
from src.flywheel import Flywheel
from src.mcp_server import handle

PAYLOAD = {"order_no": "WO-1", "session_id": "S1", "asset_id": "EQ-PORT-CRANE-03",
           "fault_code": "ERR04", "priority": "P2",
           "safety_brief": "高压作业：停电、验电、放电、装设接地线、挂牌上锁",
           "spare_parts": [], "assignee_group": "电气一班"}


def test_idempotent_create():
    s = Store()
    a, d1 = s.create(dict(PAYLOAD))
    b, d2 = s.create(dict(PAYLOAD))
    assert not d1 and d2 and a.order_no == b.order_no


def test_illegal_transition():
    s = Store()
    wo, _ = s.create(dict(PAYLOAD))
    with pytest.raises(IllegalTransition):
        s.transit(wo.order_no, "已关闭")


def test_safety_brief_required():
    bad = dict(PAYLOAD, safety_brief="直接上")
    with pytest.raises(Exception):
        WorkOrder(**bad)


def test_erp_degrade():
    query_stock("SP-INV-IGBT-03")
    assert query_stock("SP-INV-IGBT-03", fail=True)["stale"]


def test_risk_review():
    assert risk_level(high_voltage=True)["need_review"]
    assert not risk_level()["need_review"]


def test_flywheel_two_reviewers():
    fw = Flywheel()
    fw.submit({"case": "x"})
    fw.review(0, ["a"], approve=True)
    with pytest.raises(ValueError):
        fw.merge(0)


def test_mcp_tools_list():
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert len(r["result"]["tools"]) >= 3
