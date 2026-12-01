# -*- coding: utf-8 -*-
"""
API 冒烟测试
-----------
使用 FastAPI TestClient 启动应用（触发 lifespan），验证核心接口。
运行：cd 02-研发 && python -m pytest tests -q
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_health_and_knowledge() -> None:
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["knowledge_ready"] is True

        stats = client.get("/api/knowledge/stats").json()
        assert stats["documents"] >= 20
        assert stats["cases"] >= 50


def test_workorders_four_states() -> None:
    with TestClient(app) as client:
        data = client.get("/api/workorders?limit=50").json()
        statuses = {item["status"] for item in data["workorders"]}
        assert {"待审批", "已派工", "待审核", "已关闭"} <= statuses


def test_retrieval_err04() -> None:
    with TestClient(app) as client:
        resp = client.post("/api/retrieval/search", json={
            "query": "主起升汇川变频器跳红灯报04，应该怎么排查？",
            "strategy": "parent_child", "top_k": 3,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"], "检索结果不应为空"
        assert "ERR04" in data["normalized_query"]


def test_diagnosis_six_elements() -> None:
    with TestClient(app) as client:
        resp = client.post("/api/diagnosis", json={
            "query": "主起升变频器报04，启动不了，需要换什么备件？",
            "device_id": "EQ-PORT-CRANE-03", "site_id": "East_China", "mode": "single",
        })
        assert resp.status_code == 200
        data = resp.json()
        for key in ("fault_classification", "confidence_score", "evidence_sources",
                    "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"):
            assert key in data
        assert data["repair_steps_with_safety"][0]["is_safety_warning"] is True


def test_mcp_and_eval() -> None:
    with TestClient(app) as client:
        tools = client.get("/api/mcp/tools").json()
        assert len(tools["tools"]) == 5

        report = client.get("/api/eval/latest")
        assert report.status_code == 200
        assert report.json()["gate"]["result"] in ("PASS", "FAIL", "SAFETY_VETO")
