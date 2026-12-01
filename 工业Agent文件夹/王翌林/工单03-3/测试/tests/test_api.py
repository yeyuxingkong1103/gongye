# -*- coding: utf-8 -*-
"""FastAPI 接口测试：健康检查、诊断、人工审核恢复、SCADA、安全规则与 Trace。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from wo033.api import server

QUERY = "ERR04 驱动器过温告警，IGBT温度88度"


@pytest.fixture(scope="module")
def client(runtime):
    server.app.state.single = runtime
    server.app.state.multi = None
    server.app.state.sessions = {}
    test_client = TestClient(server.app)
    yield test_client
    test_client.close()


def test_health(client):
    resp = client.get("/health")
    body = resp.json()
    assert resp.status_code == 200 and body["code"] == 0
    assert body["data"]["status"] == "up"
    assert body["data"]["service"] == "wo033-diagnosis-agent"


def test_scada_points_endpoint(client):
    resp = client.get("/api/v1/scada/points", params={"device_id": "EQ-PORT-CRANE-03"})
    data = resp.json()["data"]
    assert data["applicable"] is True
    assert data["data_status"] == "MOCK"
    assert data["points"]


def test_safety_rules_endpoint(client):
    data = client.get("/api/v1/safety/rules").json()["data"]
    assert data["version"] == "safety-ruleset-v1"
    assert len(data["rules"]) == 10
    assert data["high_risk"]


def test_metrics_and_eval_summary(client):
    metrics = client.get("/api/v1/metrics").json()["data"]
    assert "runtime" in metrics and "memory" in metrics and "guard" in metrics
    summary = client.get("/api/v1/eval/summary").json()["data"]
    assert isinstance(summary, dict)


def test_diagnose_eval_mode(client):
    resp = client.post("/api/v1/diagnose", json={
        "query": QUERY, "session_id": "API-EVAL-1", "device_id": "EQ-PORT-CRANE-03",
        "mode": "eval", "prompt_mode": "none", "architecture": "single"})
    body = resp.json()
    assert resp.status_code == 200 and body["code"] == 0
    data = body["data"]
    assert data["status"] in {"COMPLETED", "WAITING_REVIEW"}
    assert data["output"]["diagnosis"]["fault_classification"]
    assert data["output"]["meta"]["final_status"] in {"COMPLETED", "WAITING_REVIEW"}


def test_diagnose_interactive_then_resume(client):
    started = client.post("/api/v1/diagnose", json={
        "query": QUERY, "session_id": "API-INT-1", "device_id": "EQ-PORT-CRANE-03",
        "mode": "interactive", "architecture": "single"}).json()["data"]
    assert started["status"] == "WAITING_REVIEW"
    assert started["interrupt"]

    resumed = client.post("/api/v1/sessions/API-INT-1/resume", json={
        "reviewer": "主管", "role": "supervisor", "approved": True,
        "comment": "同意检修", "architecture": "single"}).json()["data"]
    assert resumed["status"] == "COMPLETED"
    assert resumed["output"]["meta"]["dispatch_allowed"] is True

    state = client.get("/api/v1/sessions/API-INT-1").json()["data"]
    assert state["session_id"] == "API-INT-1"
    assert state["next"] == []


def test_unknown_session_and_trace_404(client):
    assert client.get("/api/v1/sessions/NOT-EXIST").status_code == 404
    assert client.get("/api/v1/traces/TR-NOT-EXIST").status_code == 404
