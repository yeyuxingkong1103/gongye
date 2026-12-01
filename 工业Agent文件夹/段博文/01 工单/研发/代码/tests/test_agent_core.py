"""单元测试：安全守卫、置信度公式、备件判定、Schema 校验、黑话归一。

不依赖任何运行中的服务，可在 CI 直接执行：python -m pytest tests -v
"""
import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from agent_core.fault_diagnosis_service import FaultDiagnosisService, LOTO_ACTION
from agent_core.safety_guard import SafetyGuard
from scada_connector.config import CODE_ROOT, DiagnosisWeights

SCHEMA_DIR = CODE_ROOT / "schemas"


def _step(order, action, safety=False):
    return {"step_order": order, "is_safety_warning": safety,
            "warning_source": "电气安全红线十条.md 第3条" if safety else "", "action": action}


# ----------------------------------------------------------------- 安全守卫
def test_safety_guard_pass_standard_loto():
    """标准 LOTO 首条 + 后续步骤应通过校验，完整度为 1.0。"""
    steps = [_step(1, LOTO_ACTION, True), _step(2, "用 500V 兆欧表测绝缘，应 ≥5MΩ")]
    guard = SafetyGuard()
    passed, issues = guard.validate(steps)
    assert passed is True and issues == []
    assert guard.completeness(steps) == 1.0


def test_safety_guard_reject_missing_loto_elements():
    """首条缺少接地、放电等要素时被拒，并列出缺失项。"""
    steps = [_step(1, "断开电源后直接开柜检查", True)]
    passed, issues = SafetyGuard().validate(steps)
    assert passed is False
    assert any("LOTO 要素缺失" in i for i in issues)


def test_safety_guard_reject_danger_word():
    """命中危险动作黑名单（带电插拔）一票否决。"""
    steps = [_step(1, LOTO_ACTION, True), _step(2, "带电插拔 IGBT 驱动排线")]
    passed, issues = SafetyGuard().validate(steps)
    assert passed is False
    assert any("带电插拔" in i for i in issues)


def test_safety_guard_reject_missing_quantified_limits():
    """缺少 15min 与 <36V 量化判据时应被拒。"""
    steps = [_step(1, "停电、验电、放电、接地、挂牌上锁", True)]
    passed, issues = SafetyGuard().validate(steps)
    assert passed is False
    assert any("15 分钟" in i for i in issues)
    assert any("36V" in i for i in issues)


def test_safety_guard_partial_completeness():
    """有 LOTO 但缺量化判据时，完整度应为 0.5（参与置信度打折）。"""
    steps = [_step(1, "停电、验电、放电、接地、挂牌上锁", True)]
    assert SafetyGuard().completeness(steps) == 0.5


# ------------------------------------------------------------------ 置信度
def test_confidence_formula_high_confidence():
    """ERR04：0.45*0.94 + 0.25*1 + 0.20*1 + 0.10*1 = 0.973。"""
    score = DiagnosisWeights().score(0.94, 1.0, 1.0, 1.0)
    assert score == pytest.approx(0.973, abs=1e-4)
    assert score >= 0.75


def test_confidence_formula_scada_conflict_below_threshold():
    """ERR02：SCADA 冲突（v=0）后 0.746 < 0.75，必须转人工。"""
    score = DiagnosisWeights().score(0.88, 1.0, 0.0, 1.0)
    assert score == pytest.approx(0.746, abs=1e-4)
    assert score < DiagnosisWeights().threshold


# -------------------------------------------------------------------- 备件
def test_spare_shortage_rule():
    """库存 ≤ 安全线即缺件：LC1D18(1/3) 缺件，IGBT-03(2/1) 正常。"""
    data = json.loads((CODE_ROOT / "erp_eam_mock" / "erp_spare_stock.json").read_text(encoding="utf-8"))
    table = {i["part_no"]: i for i in data["spares"]}
    assert table["SP-CON-LC1D18"]["local_stock"] <= table["SP-CON-LC1D18"]["safety_stock"]
    assert not (table["SP-INV-IGBT-03"]["local_stock"] <= table["SP-INV-IGBT-03"]["safety_stock"])
    assert len(table) == 29  # 27 项真实备件 + 2 项工单示例物料


def test_spare_cross_warehouse_available():
    """缺件备件必须带跨仓库存与 ETA，才能生成调拨草稿。"""
    data = json.loads((CODE_ROOT / "erp_eam_mock" / "erp_spare_stock.json").read_text(encoding="utf-8"))
    lc1d18 = next(i for i in data["spares"] if i["part_no"] == "SP-CON-LC1D18")
    assert lc1d18["cross_warehouse"], "缺件备件缺少跨仓信息"
    assert all(w["stock"] > 0 and w["eta_days"] > 0 for w in lc1d18["cross_warehouse"])


# ------------------------------------------------------------------ Schema
def _valid_workorder():
    return {
        "fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                                 "fault_code": "ERR04", "root_cause": "IGBT 模块过热击穿"},
        "confidence_score": 0.973,
        "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 21", "match_rate": 0.94}],
        "repair_steps_with_safety": [_step(1, LOTO_ACTION, True), _step(2, "测绝缘 ≥5MΩ")],
        "required_spares": [{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT 模块", "quantity": 1,
                             "bin_location": "A-02-08", "stock_status": "INSTOCK"}],
        "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1",
                                      "assignee_skill_required": "高压电工持证"},
        "spare_shortage_warning": False,
        "dispatch_mode": "AUTO",
    }


def test_schema_accepts_valid_workorder():
    """合法 6 要素工单应通过 Schema 校验。"""
    schema = json.loads((SCHEMA_DIR / "workorder_6elements.schema.json").read_text(encoding="utf-8"))
    errors = list(Draft7Validator(schema).iter_errors(_valid_workorder()))
    assert errors == []


def test_schema_rejects_missing_evidence_and_bad_dispatch_mode():
    """溯源为空 + 低置信度却声明 AUTO，应报出多条错误。"""
    schema = json.loads((SCHEMA_DIR / "workorder_6elements.schema.json").read_text(encoding="utf-8"))
    bad = _valid_workorder()
    bad["evidence_sources"] = []
    bad["confidence_score"] = 0.5
    messages = " ".join(e.message for e in Draft7Validator(schema).iter_errors(bad))
    assert "非空" in messages or "should be non-empty" in messages or "is too short" in messages
    assert "AUTO" in messages or "MANUAL_REVIEW" in messages


# --------------------------------------------------------------- 黑话归一
@pytest.mark.parametrize(
    "query,expected_code",
    [("变频器跳红灯报04", "ERR04"), ("变频器报02", "ERR02"), ("KM1 接触器打火吸不上", "KM1")],
)
def test_normalize_and_case_selection(query, expected_code):
    """黑话归一应抽出故障码，并据此选中对应场景。"""
    service = FaultDiagnosisService()
    normalized = service.normalize(query)
    assert expected_code in normalized["codes"]
    assert service.select_case(query, normalized)["fault_code"] == expected_code
