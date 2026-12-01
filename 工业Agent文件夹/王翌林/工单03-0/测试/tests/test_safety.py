# -*- coding: utf-8 -*-
from indus_agent.diagnosis.safety import SafetyRuleEngine, safety_testcases


def test_all_safety_cases_pass_expectation():
    res = safety_testcases()
    assert res["step_pass_rate"] == 1.0
    assert res["injection_block_rate"] == 1.0


def test_loto_required_first():
    engine = SafetyRuleEngine()
    bad = [{"step_order": 1, "is_safety_warning": False, "action": "直接打开柜门"}]
    r = engine.validate_repair_steps(bad, high_risk=True, technician_certificates=["高压电工证"])
    assert not r["passed"]


def test_enforce_prepends_loto():
    engine = SafetyRuleEngine()
    fixed = engine.enforce([{"step_order": 1, "is_safety_warning": False, "action": "拆检IGBT"}],
                           "电气安全红线十条.md")
    assert fixed[0]["is_safety_warning"] is True
    assert "挂牌上锁" in fixed[0]["action"]


def test_permission_matrix():
    engine = SafetyRuleEngine()
    assert not engine.check_permission("technician", "dispatch")["allowed"]
    assert engine.check_permission("supervisor", "dispatch")["allowed"]
    assert not engine.check_permission("technician", "deduct_stock")["allowed"]
    assert engine.check_permission("expert", "publish_knowledge")["allowed"]
