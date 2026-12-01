# -*- coding: utf-8 -*-
"""HTTP 接口：健康检查、建单鉴权、库存查询、MCP 端点与闭环演示。"""
from __future__ import annotations

import httpx
import pytest

from wo034.api.server import app


def make_client(runtime) -> httpx.AsyncClient:
    app.state.runtime = runtime
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                             base_url="http://test")


async def test_health(runtime):
    async with make_client(runtime) as client:
        resp = await client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        assert body["data"]["status"] == "up"
        assert body["data"]["tools"] >= 3


async def test_spares_endpoint(runtime):
    async with make_client(runtime) as client:
        resp = await client.get("/api/v1/spares/query",
                                params={"part_no": "SP-INV-IGBT-03", "site_id": "华东"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["is_shortage"] is True
        assert data["stock_data_status"] == "MOCK"


async def test_create_workorder_forbidden_for_low_privilege(runtime, diagnosis_g120):
    async with make_client(runtime) as client:
        resp = await client.post("/api/v1/workorders", json={
            "diagnosis": diagnosis_g120, "site_id": "华东",
            "actor": {"user_id": "T-1003", "role": "technician", "site": "华东"}})
        assert resp.status_code == 403
        assert resp.json()["code"] == "PERMISSION_DENIED"
    assert runtime.rbac.alerts()


async def test_create_and_get_workorder(runtime, diagnosis_g120):
    async with make_client(runtime) as client:
        created = await client.post("/api/v1/workorders", json={
            "diagnosis": diagnosis_g120, "site_id": "华东",
            "actor": {"user_id": "S-9001", "role": "supervisor", "site": "华东"}})
        assert created.status_code == 200
        body = created.json()["data"]
        workorder_id = body["workorder"]["workorder_id"]
        assert body["idempotent_replay"] is False
        fetched = await client.get(f"/api/v1/workorders/{workorder_id}")
        assert fetched.status_code == 200
        assert fetched.json()["data"]["main"]["status"] == "待创建"
        missing = await client.get("/api/v1/workorders/WO-NOT-EXIST")
        assert missing.status_code == 404


async def test_blocked_diagnosis_returns_409(runtime, diagnosis_g120):
    import copy

    diagnosis = copy.deepcopy(diagnosis_g120)
    diagnosis["evidence_sources"] = []
    async with make_client(runtime) as client:
        resp = await client.post("/api/v1/workorders", json={
            "diagnosis": diagnosis, "site_id": "华东",
            "actor": {"user_id": "S-9001", "role": "supervisor", "site": "华东"}})
        assert resp.status_code == 409
        assert resp.json()["code"] == "WORKORDER_BLOCKED"


async def test_demo_closed_loop_shortage(runtime):
    async with make_client(runtime) as client:
        resp = await client.post("/api/v1/demo/closed-loop", json={"scenario": "shortage"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["blocked"] is True
        assert data["transfer_drafts"]


async def test_mcp_endpoint(runtime):
    async with make_client(runtime) as client:
        resp = await client.post("/api/v1/mcp", json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert resp.status_code == 200
        tools = resp.json()["result"]["tools"]
        assert len(tools) >= 3
        called = await client.post("/api/v1/mcp", json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "erp.query_spare_inventory",
                       "arguments": {"part_no": "SP-INV-IGBT-03", "site_id": "华东"},
                       "actor": {"user_id": "S-9001", "role": "supervisor",
                                 "site": "华东"}}})
        text = called.json()["result"]["content"][0]["text"]
        assert '"ok": true' in text


async def test_metrics_endpoint(runtime):
    async with make_client(runtime) as client:
        resp = await client.get("/api/v1/metrics")
        data = resp.json()["data"]
        assert "storage" in data and "mcp" in data and "knowledge" in data
        assert data["storage"]["mysql"]["backend"] in ("sqlite", "mysql")


async def test_knowledge_versions_endpoint(runtime):
    async with make_client(runtime) as client:
        resp = await client.get("/api/v1/knowledge/versions")
        data = resp.json()["data"]
        assert data["current"] == "v0.1.0"
        assert data["versions"]
