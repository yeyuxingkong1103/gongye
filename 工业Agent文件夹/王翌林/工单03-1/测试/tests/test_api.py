# -*- coding: utf-8 -*-
"""HTTP 接口自动化测试（pytest + FastAPI TestClient）。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from wo031.api.server import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "up"


def test_assets_and_trace(artifacts):
    response = client.get("/api/v1/assets", params={"limit": 5})
    body = response.json()
    assert response.status_code == 200 and body["code"] == 0
    assert body["data"]["total"] >= 1
    doc_id = body["data"]["items"][0]["doc_id"]
    traced = client.get(f"/api/v1/assets/{doc_id}").json()
    assert traced["data"]["sha256"]


def test_knowledge_by_fault_code(artifacts):
    body = client.get("/api/v1/knowledge", params={"fault_code": "ERR04"}).json()
    assert body["data"]["total"] >= 1
    assert any(item["device_id"] == "EQ-PORT-CRANE-03" for item in body["data"]["items"])


def test_search_returns_top3(artifacts):
    body = client.post("/api/v1/knowledge/search",
                       json={"query": "变频器 ERR04 过流怎么处理", "top_k": 3}).json()
    assert body["code"] == 0
    assert len(body["data"]["hits"]) <= 3
    assert all("memory_type" in hit for hit in body["data"]["hits"])


def test_graph_fault_endpoint(artifacts):
    body = client.get("/api/v1/graph/fault/ERR04").json()
    assert body["code"] == 0 and body["data"]["found"] is True
    assert body["data"]["spares"]


def test_metrics_endpoint(artifacts):
    body = client.get("/api/v1/metrics").json()
    data = body["data"]
    assert data["assets"]["doc_count"] >= 17
    assert data["graph"]["nodes"] > 100
