# -*- coding: utf-8 -*-
"""ScadaLTSClient 单元测试（pytest，使用假 Session，不依赖真实 Scada-LTS）。"""
import os
import sys
import json
from copy import deepcopy
from pathlib import Path

import pytest
import requests
from jsonschema import Draft7Validator, FormatChecker

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "研发" / "src"))
from scada_lts_client import ScadaLTSClient, PointValue  # noqa: E402


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text="", url="http://scada.local/Scada-LTS/watch_list.shtm"):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.url = url

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """记录请求并按预设队列返回响应。"""

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []
        self.auth = None
        self.headers = {}
        self.closed = False

    def _next(self):
        return self.responses.pop(0) if self.responses else FakeResponse(200, {})

    def get(self, url, params=None, timeout=None):
        self.calls.append(("GET", url, params))
        return self._next()

    def post(self, url, json=None, data=None, timeout=None, allow_redirects=True):
        self.calls.append(("POST", url, json if json is not None else data))
        return self._next()

    def close(self):
        self.closed = True


def make_client(responses):
    return ScadaLTSClient("http://scada.local/Scada-LTS", session=FakeSession(responses))


def test_get_point_value_dict():
    client = make_client([FakeResponse(200, {
        "xid": "DP_INVERTER_01_DC_VOLT", "value": 612.4, "unit": "V",
        "timestamp": "2026-11-27T13:30:05+08:00", "quality": "GOOD"
    })])
    point = client.get_point_value("DP_INVERTER_01_DC_VOLT")
    assert point.xid == "DP_INVERTER_01_DC_VOLT"
    assert point.value == 612.4
    assert point.unit == "V"
    assert point.quality == "GOOD"


def test_get_point_value_raw_number_marks_unknown_quality():
    client = make_client([FakeResponse(200, None, text="612.4")])
    point = client.get_point_value("DP_INVERTER_01_DC_VOLT")
    assert point.value == "612.4"
    assert point.quality == "UNKNOWN"


def test_get_latest_values_items():
    client = make_client([FakeResponse(200, {"items": [
        {"xid": "A", "value": 1, "quality": "GOOD"},
        {"xid": "B", "value": 2, "quality": "BAD"},
    ]})])
    points = client.get_latest_values(["A", "B"])
    assert [p.xid for p in points] == ["A", "B"]
    assert points[1].quality == "BAD"


def test_get_latest_values_fallback_to_single_point():
    client = make_client([
        FakeResponse(404),  # 批量端点不存在
        FakeResponse(200, {"xid": "A", "value": "540.0", "enabled": True}),
        FakeResponse(200, {"xid": "B", "value": "88.0", "enabled": True}),
    ])
    points = client.get_latest_values(["A", "B"])
    assert [p.xid for p in points] == ["A", "B"]
    assert points[0].quality == "GOOD"
    assert points[1].value == "88.0"


def test_search_active_events_builds_query():
    client = make_client([FakeResponse(200, {"rows": [
        {"id": 1, "message": "ERR04: Hardware Overcurrent", "alarmLevel": 3}
    ], "total": 1})])
    events = client.search_active_events(acknowledged=False, alarm_level="critical")
    assert events[0]["message"].startswith("ERR04")
    method, url, payload = client.session.calls[0]
    assert method == "POST"
    assert url.endswith("/api/events/search/")
    assert payload["alarmLevel"] == 3
    assert payload["status"] == "ACTIVE"


def test_evaluate_threshold_high():
    point = PointValue("DP_INVERTER_01_DC_VOLT", 612.4, "V")
    result = ScadaLTSClient.evaluate_against_threshold(point, 486, 594)
    assert result["verdict"] == "HIGH"


def test_evaluate_threshold_normal_and_unparsable():
    assert ScadaLTSClient.evaluate_against_threshold(PointValue("X", 540), 486, 594)["verdict"] == "NORMAL"
    assert ScadaLTSClient.evaluate_against_threshold(PointValue("X", "N/A"), 486, 594)["verdict"] == "UNPARSABLE"


def test_401_raises_permission_error():
    client = make_client([FakeResponse(401)])
    with pytest.raises(PermissionError):
        client.get_point_value("X")


def test_404_raises_lookup_error():
    client = make_client([FakeResponse(404)])
    with pytest.raises(LookupError):
        client.get_point_value("NOT_EXIST")


def test_login_success_and_context_manager_close():
    fake = FakeSession([FakeResponse(200, {})])
    client = ScadaLTSClient("http://scada.local/Scada-LTS", session=fake)
    assert client.login() is True
    with client:
        pass
    assert fake.closed is True


@pytest.fixture
def workorder_contract():
    directory = Path(__file__).resolve().parents[2]
    schema = json.loads((directory / "设计" / "02_数据源与接口" / "workorder_six_elements.schema.json").read_text(encoding="utf-8"))
    workorder = json.loads((directory / "测试" / "fixtures" / "eam_workorder_mock.json").read_text(encoding="utf-8"))["workorder"]
    Draft7Validator.check_schema(schema)
    return Draft7Validator(schema, format_checker=FormatChecker()), workorder


def test_workorder_schema_accepts_safety_first_sample(workorder_contract):
    validator, workorder = workorder_contract
    validator.validate(workorder)


@pytest.mark.parametrize("case", [
    "unsafe_first", "missing_order_one", "reversed_steps",
    "missing_first_order", "missing_first_safety", "missing_later_action",
])
def test_workorder_schema_rejects_invalid_steps(workorder_contract, case):
    validator, sample = workorder_contract
    workorder = deepcopy(sample)
    steps = workorder["repair_steps_with_safety"]
    if case == "unsafe_first":
        steps[0]["is_safety_warning"] = False
        steps[1]["is_safety_warning"] = True
    elif case == "missing_order_one":
        for step in steps:
            step["step_order"] += 1
    elif case == "reversed_steps":
        steps.reverse()
    elif case == "missing_first_order":
        del steps[0]["step_order"]
    elif case == "missing_first_safety":
        del steps[0]["is_safety_warning"]
    elif case == "missing_later_action":
        del steps[1]["action"]
    errors = list(validator.iter_errors(workorder))
    assert errors
    assert any(list(error.absolute_path)[0] == "repair_steps_with_safety" for error in errors)


@pytest.mark.parametrize("evidence", [
    {"source": "故障案例库.md", "section": "案例 21"},
    {"source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP"},
    {"source": "故障案例库.md", "section": "案例 21", "metric": "DP_INVERTER_01_TEMP"},
])
def test_workorder_schema_accepts_valid_evidence(workorder_contract, evidence):
    validator, workorder = workorder_contract
    workorder["evidence_sources"] = [evidence]
    validator.validate(workorder)


@pytest.mark.parametrize("evidence", [
    [],
    [{}],
    [{"section": "案例 21"}],
    [{"source": "", "section": "案例 21"}],
    [{"source": " \t\n", "section": "案例 21"}],
    [{"source": "\u3000\u00a0", "metric": "DP_INVERTER_01_TEMP"}],
    [{"source": "Scada-LTS"}],
    [{"source": "故障案例库.md", "section": ""}],
    [{"source": "故障案例库.md", "section": " \t\n"}],
    [{"source": "Scada-LTS", "metric": ""}],
    [{"source": "Scada-LTS", "metric": "\u3000\u00a0"}],
    [{"source": "Scada-LTS", "section": "", "metric": "DP_INVERTER_01_TEMP"}],
    [{"source": "故障案例库.md", "section": "案例 21", "metric": ""}],
    [{"source": None, "section": "案例 21"}],
    [{"source": "故障案例库.md", "section": None}],
    [{"source": "Scada-LTS", "metric": None}],
    [{"source": "故障案例库.md", "section": "案例 21"}, {"source": "Scada-LTS", "metric": ""}],
])
def test_workorder_schema_rejects_empty_evidence(workorder_contract, evidence):
    validator, workorder = workorder_contract
    workorder["evidence_sources"] = evidence
    errors = list(validator.iter_errors(workorder))
    assert errors
    assert any(list(error.absolute_path)[0] == "evidence_sources" for error in errors)
