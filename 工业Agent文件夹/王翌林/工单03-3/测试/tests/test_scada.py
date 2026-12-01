# -*- coding: utf-8 -*-
"""SCADA-LTS 适配测试：MOCK 标识、Quality、阈值交叉校验、超时重试与降级、并发。"""
from __future__ import annotations

import pytest

from wo033.scada.client import ScadaClient
from wo033.scada.service import ScadaService

DEVICE = "EQ-PORT-CRANE-03"


def _service(scenario="err04_overheat", retries=2):
    return ScadaService(mode="mock", scenario=scenario, timeout_s=0.05,
                        retries=retries, persist_logs=False)


async def test_mock_login_marks_data_status():
    client = ScadaClient(mode="mock", persist_logs=False)
    session = await client.login()
    assert session["dataStatus"] == "MOCK"
    assert session["source"] == "MOCK_SCADA_LTS"


async def test_query_points_marks_mock_and_concurrency():
    client = ScadaClient(mode="mock", persist_logs=False)
    result = await client.query_points(["DP_CRANE_U_CURRENT", "DP_INVERTER_01_TEMP"],
                                       concurrency=8)
    assert len(result["points"]) == 2
    assert result["mode"] == "MOCK"
    assert all(p["raw"]["dataStatus"] == "MOCK" for p in result["points"])
    assert result["call"]["concurrency"] == 8


async def test_err04_scenario_threshold_and_quality():
    scada = await _service("err04_overheat").fetch_for_device(DEVICE)
    assert scada["applicable"] is True
    assert scada["data_status"] == "MOCK"
    assert scada["quality_summary"]["total"] == 8
    assert scada["quality_summary"]["good"] == 8
    igbt = next(p for p in scada["points"] if p["xid"] == "DP_INVERTER_01_TEMP")
    assert igbt["status"] == "HIGH" and igbt["value"] == 88.0
    assert scada["cross_check"]["consistency"] == "CONFLICT"
    assert any("IGBT散热温度" in v for v in scada["cross_check"]["violations"])
    assert scada["cross_check"]["alarm_codes"] == ["ERR04"]


async def test_three_phase_imbalance_check():
    scada = await _service("err04_overheat").fetch_for_device(DEVICE)
    imbalance = next(c for c in scada["cross_check"]["checks"]
                     if c["check"] == "三相电流不平衡度")
    assert imbalance["passed"] is True
    assert imbalance["value"] < 10


async def test_bad_quality_flags():
    scada = await _service("bad_quality").fetch_for_device(DEVICE)
    assert scada["quality_summary"]["bad"] >= 1
    igbt = next(p for p in scada["points"] if p["xid"] == "DP_INVERTER_01_TEMP")
    assert igbt["quality"] == "BAD" and igbt["value"] is None
    assert "DP_INVERTER_01_TEMP" in scada["cross_check"]["bad_quality_points"]


async def test_stale_quality_and_age():
    scada = await _service("stale").fetch_for_device(DEVICE)
    assert scada["quality_summary"]["stale"] == 8
    assert max(p["age_s"] for p in scada["points"]) >= 60


async def test_timeout_retries_then_success():
    client = ScadaClient(mode="mock", scenario="timeout", timeout_s=0.05, retries=2,
                         persist_logs=False)
    result = await client.query_points(["DP_CRANE_U_CURRENT"], concurrency=1)
    row = result["points"][0]
    assert row["attempts"] == 3
    assert row["degraded"] is False
    assert row["raw"]["dataStatus"] == "MOCK"


async def test_timeout_exhausted_degrades_to_historical():
    client = ScadaClient(mode="mock", scenario="timeout", timeout_s=0.05, retries=0,
                         persist_logs=False)
    result = await client.query_points(["DP_CRANE_U_CURRENT"], concurrency=1)
    row = result["points"][0]
    assert row["degraded"] is True and row["attempts"] == 1
    assert row["raw"]["dataStatus"] == "HISTORICAL"
    assert result["degraded"] is True


async def test_unknown_device_not_applicable():
    scada = await _service("err04_overheat").fetch_for_device("EQ-UNKNOWN-99")
    assert scada["applicable"] is False
    assert scada["data_status"] == "NOT_APPLICABLE"
    assert scada["points"] == []


async def test_normal_scenario_no_violation():
    scada = await _service("normal").fetch_for_device(DEVICE)
    assert scada["cross_check"]["consistency"] == "CONSISTENT"
    assert scada["cross_check"]["alarm_codes"] == []


async def test_raw_response_log_kept(tmp_path, monkeypatch):
    import wo033.scada.client as client_mod

    raw = tmp_path / "raw.jsonl"
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setattr(client_mod, "RAW_LOG", raw)
    monkeypatch.setattr(client_mod, "CALL_LOG", calls)
    client = ScadaClient(mode="mock", persist_logs=True)
    await client.query_points(["DP_CRANE_U_CURRENT"], concurrency=2)
    assert raw.exists() and raw.read_text(encoding="utf-8").strip()
    assert calls.exists() and "scada_query_points" in calls.read_text(encoding="utf-8")


@pytest.mark.parametrize("scenario", ["err04_overheat", "normal", "stale", "bad_quality"])
async def test_scenarios_never_report_real(scenario):
    scada = await _service(scenario).fetch_for_device(DEVICE)
    assert scada["data_status"] != "REAL"
    assert scada["scada_mode"] == "MOCK"
