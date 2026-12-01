# -*- coding: utf-8 -*-
"""HTTP 接口自动化测试（FastAPI TestClient）。"""

import unittest

from fastapi.testclient import TestClient

from src.api.app import app

HEADERS = {"X-API-Key": "dev-key"}


class TestAPI(unittest.TestCase):
    """鉴权、诊断、检索、库存与工单接口。"""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()          # 触发 lifespan 预热
        cls.diagnosis = None

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def test_health_without_key(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")

    def test_auth_required(self):
        resp = self.client.post("/api/v1/diagnose", json={"query": "ERR04"})
        self.assertEqual(resp.status_code, 401)

    def test_diagnose_and_trace(self):
        resp = self.client.post("/api/v1/diagnose",
                                json={"query": "主起升变频器跳红灯报04，怎么处理？"},
                                headers=HEADERS)
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["result"]["fault_classification"]["fault_code"], "ERR04")
        TestAPI.diagnosis = data["result"]
        trace = self.client.get(f"/api/v1/trace/{data['trace_id']}", headers=HEADERS)
        self.assertEqual(trace.status_code, 200)
        self.assertTrue(trace.json()["spans"])

    def test_retrieve(self):
        resp = self.client.post("/api/v1/retrieve",
                                json={"query": "KM1 接触器打火", "top_k": 3, "scheme": "anchor"},
                                headers=HEADERS)
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(len(resp.json()["results"]), 3)

    def test_inventory(self):
        resp = self.client.get("/api/v1/inventory",
                               params={"part_no": "SP-INV-IGBT-03", "site_id": "East_China"},
                               headers=HEADERS)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["data"]["is_shortage"])

    def test_workorder_lifecycle(self):
        if not TestAPI.diagnosis:
            self.skipTest("依赖诊断结果")
        payload = {"diagnosis": TestAPI.diagnosis, "device_id": "EQ-PORT-CRANE-03",
                   "site_id": "East_China", "operator": "主管A",
                   "operator_role": "supervisor"}
        created = self.client.post("/api/v1/workorder", json=payload, headers=HEADERS)
        self.assertEqual(created.status_code, 200, created.text)
        wo = created.json()
        self.assertTrue(wo["ok"])
        workorder_id = wo["workorder_id"]
        detail = self.client.get(f"/api/v1/workorder/{workorder_id}", headers=HEADERS)
        self.assertEqual(detail.status_code, 200)
        approved = self.client.post(f"/api/v1/workorder/{workorder_id}/approve",
                                    json={"operator": "主管A", "role": "supervisor"},
                                    headers=HEADERS)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "已派工")

    def test_role_forbidden(self):
        resp = self.client.post("/api/v1/workorder/WO-NOT-EXIST/approve",
                                json={"operator": "技师A", "role": "technician"},
                                headers=HEADERS)
        self.assertEqual(resp.status_code, 403)

    def test_metrics(self):
        resp = self.client.get("/metrics")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("ia_requests_total", resp.text)


if __name__ == "__main__":
    unittest.main()
