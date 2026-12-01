# -*- coding: utf-8 -*-
"""HTTP 冒烟测试：登录 → 诊断 → 建单 → 追踪 → 设备/备件/离线包 → 备份。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

with TestClient(app) as client:
    health = client.get("/health")
    print("health", health.status_code, health.json()["status"])

    login = client.post("/api/v1/auth/login", json={"username": "tech01", "password": "tech123"})
    print("login", login.status_code, login.json()["data"]["user"])
    token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    meta = client.get("/api/v1/meta")
    print("meta", meta.status_code, meta.json()["data"]["models"])

    diag = client.post("/api/v1/diagnose", headers=headers, json={
        "text": "门机03号主起升变频器跳红灯报04，设备启动不了，帮我分析原因并给维修步骤",
        "device_no": "EQ-PORT-CRANE-03", "create_workorder": True})
    data = diag.json()["data"]
    print("diagnose", diag.status_code, "trace", data["trace_id"], "code", data["result"]["fault_code"],
          "confidence", data["result"]["confidence_score"], "workorder", data["workorder"].get("work_order_no"))

    trace = client.get(f"/api/v1/traces/{data['trace_id']}", headers=headers)
    print("trace", trace.status_code, "spans", len(trace.json()["data"]["spans"]))

    orders = client.get("/api/v1/workorders", headers=headers)
    print("workorders", orders.status_code, len(orders.json()["data"]))

    devices = client.get("/api/v1/devices", headers=headers)
    print("devices", devices.status_code, len(devices.json()["data"]))

    spares = client.get("/api/v1/spares?code=ERR04", headers=headers)
    print("spares", spares.status_code, [s["name"] for s in spares.json()["data"]])

    offline = client.get("/api/v1/offline/bundle?device_no=EQ-PORT-CRANE-03", headers=headers)
    print("offline", offline.status_code, len(offline.json()["data"]["knowledge"]))

    admin = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
    ah = {"Authorization": f"Bearer {admin.json()['data']['access_token']}"}
    backup = client.post("/api/v1/admin/backup?note=smoke", headers=ah)
    print("backup", backup.status_code, backup.json()["data"]["file"].split("\\")[-1])
    audit = client.get("/api/v1/admin/audit?limit=5", headers=ah)
    print("audit", audit.status_code, len(audit.json()["data"]))
    overview = client.get("/api/v1/admin/overview", headers=ah)
    print("overview", overview.status_code, overview.json()["data"]["counts"])

    denied = client.get("/api/v1/admin/audit", headers=headers)
    print("rbac-denied", denied.status_code)
