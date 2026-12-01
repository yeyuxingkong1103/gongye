# -*- coding: utf-8 -*-
"""Integration layer unit tests: breaker / degradation / compensation / webhook / RBAC.

Run: python -m unittest discover -s src/tests -v
(Standard library unittest only; no pytest dependency, fully offline.)
"""
from __future__ import annotations

import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.integration import mocks                                   # noqa: E402
from src.integration.clients import ScadaClient, ERPClient, EAMClient   # noqa: E402
from src.integration.rbac import (AccessDenied, Principal,           # noqa: E402
                                  assert_device_access, assert_write, can_write,
                                  scada_allowed, site_of_device)
from src.integration.webhook import WebhookReceiver                 # noqa: E402

for _s in ("scada", "erp", "eam"):
    mocks.set_fault(_s, "OK")


class _Base(unittest.TestCase):
    """Reset global fault switches before each test (mocks are module singletons)."""

    def setUp(self):
        for s in ("scada", "erp", "eam"):
            mocks.set_fault(s, "OK")


class TestScadaDegradation(_Base):
    def test_normal_read(self):
        p = ScadaClient().read_point("DP_INVERTER_01_TEMP")
        self.assertEqual(p["status"], "OK")
        self.assertEqual(p["data_status"], "MOCK")      # red line: must be labelled MOCK
        self.assertEqual(p["verdict"], "ALARM")

    def test_error_then_degrade(self):
        mocks.set_fault("scada", "ERROR")
        c = ScadaClient()
        p = c.read_point("DP_INVERTER_01_TEMP")
        self.assertEqual(p["status"], "DEGRADED")
        self.assertIsNone(p["value"])                   # never fabricate a value
        self.assertEqual(p["data_status"], "UNAVAILABLE")
        self.assertEqual(c.call_log[0]["attempts"], 1 + c.spec["retries"])

    def test_bad_quality_not_used(self):
        mocks.set_fault("scada", "OK", bad_quality=True)
        p = ScadaClient().read_point("DP_INVERTER_01_TEMP")
        self.assertEqual(p["status"], "DEGRADED")
        self.assertEqual(p["quality"], "BAD")

    def test_circuit_opens_after_threshold(self):
        mocks.set_fault("scada", "ERROR")
        c = ScadaClient()
        for _ in range(c.spec["circuit_breaker"]["failure_threshold"]):
            c.read_point("DP_INVERTER_01_TEMP")
        self.assertEqual(c.breaker.state, "OPEN")
        before = len(c.call_log)
        c.read_point("DP_INVERTER_01_TEMP")
        self.assertEqual(len(c.call_log), before + 1)
        self.assertIn("circuit_open", c.call_log[-1]["error"])
        self.assertEqual(c.call_log[-1]["attempts"], 0)   # breaker open: no downstream call

    def test_concurrent_points(self):
        res = ScadaClient().read_points(["DP_INVERTER_01_TEMP", "DP_MOTOR_01_TEMP",
                                        "DP_ALARM_CODE"])
        self.assertEqual(res["ok"], 3)
        self.assertEqual(res["concurrency"], 3)


class TestERPCompensation(_Base):
    def test_shortage_flag(self):
        d = ERPClient().query_stock("SP-LV-CONT-03")
        self.assertTrue(d["is_shortage"])
        self.assertEqual(d["stock_status"], "OK")

    def test_failure_blocks_dispatch_and_queues(self):
        mocks.set_fault("erp", "ERROR")
        c = ERPClient()
        d = c.query_stock("SP-LV-CONT-03")
        self.assertEqual(d["stock_status"], "UNKNOWN")
        self.assertTrue(d["auto_dispatch_blocked"])
        self.assertGreaterEqual(len(c.compensate_queue), 1)
        mocks.set_fault("erp", "OK")
        rep = c.replay_compensation()
        self.assertGreaterEqual(rep["replayed"], 1)
        self.assertEqual(rep["remaining"], 0)

    def test_transfer_is_draft_only(self):
        d = ERPClient().create_transfer_draft("SP-LV-CONT-03", 2, "South_China")
        self.assertEqual(d["status"], "DRAFT")


class TestEAMOutbox(_Base):
    def test_create_and_idempotent(self):
        c = EAMClient()
        wid = "WO-UT-%d" % int(time.time() * 1000)
        a = c.create_workorder({"workorder_id": wid, "device_id": "EQ-PORT-CRANE-03"})
        b = c.create_workorder({"workorder_id": wid, "device_id": "EQ-PORT-CRANE-03"})
        self.assertEqual(a["status"], "待派工")
        self.assertTrue(b.get("idempotent_hit"))

    def test_outbox_replay(self):
        mocks.set_fault("eam", "ERROR")
        c = EAMClient()
        wid = "WO-OB-%d" % int(time.time() * 1000)
        out = c.create_workorder({"workorder_id": wid, "device_id": "EQ-PORT-CRANE-03"})
        self.assertEqual(out["status"], "PENDING_SYNC")
        self.assertEqual(len(c.outbox), 1)
        mocks.set_fault("eam", "OK")
        rep = c.replay_outbox()
        self.assertEqual(rep["replayed"], 1)
        self.assertEqual(rep["remaining"], 0)

    def test_match_technician_requires_certs(self):
        res = EAMClient().match_technician(["高压电工", "变频器"])
        ids = [t["technician_id"] for t in res["candidates"]]
        self.assertIn("T-EC-0142", ids)
        self.assertNotIn("T-EC-0208", ids)       # unqualified technician hard-filtered


class TestWebhookIdempotency(_Base):
    def setUp(self):
        super().setUp()
        self.w = WebhookReceiver(secret="unit-test-secret")
        self.w.insecure_mode = False

    @staticmethod
    def _body(event_id):
        return json.dumps({"event_id": event_id,
                           "event_type": "WORKORDER_STATUS_CHANGED",
                           "workorder_id": "WO-WH-1", "to_status": "维修中"}).encode()

    def test_duplicate_event_dropped(self):
        body = self._body("evt-dup-%d" % int(time.time() * 1000))
        ts = str(int(time.time()))
        sig = self.w.sign(ts, body)
        first = self.w.receive(body=body, signature=sig, timestamp=ts)
        second = self.w.receive(body=body, signature=sig, timestamp=ts)
        self.assertTrue(first["accepted"])
        self.assertTrue(second["duplicate"])
        self.assertFalse(second["accepted"])

    def test_bad_signature_rejected(self):
        body = self._body("evt-bad-%d" % int(time.time() * 1000))
        res = self.w.receive(body=body, signature="sha256=deadbeef",
                             timestamp=str(int(time.time())))
        self.assertEqual(res["status"], 401)
        self.assertEqual(res["reason"], "bad_signature")

    def test_replay_old_timestamp_rejected(self):
        body = self._body("evt-old-%d" % int(time.time() * 1000))
        old_ts = str(int(time.time()) - 3600)
        res = self.w.receive(body=body, signature=self.w.sign(old_ts, body),
                             timestamp=old_ts)
        self.assertFalse(res["accepted"])
        self.assertIn("timestamp_skew", res["reason"])


class TestRBAC(_Base):
    def setUp(self):
        super().setUp()
        self.tech = Principal("张技师", "technician", "East_China")
        self.supervisor = Principal("李主管", "supervisor", "East_China")
        self.expert = Principal("王专家", "expert", "Center")

    def test_site_mapping(self):
        self.assertEqual(site_of_device("EQ-PORT-CRANE-03"), "East_China")
        self.assertEqual(site_of_device("EQ-MET-MILL-01"), "South_China")

    def test_cross_site_denied_for_technician(self):
        with self.assertRaises(AccessDenied) as ctx:
            assert_device_access(self.tech, "EQ-MET-MILL-01")
        self.assertEqual(ctx.exception.code, "CROSS_SITE_DENIED")

    def test_expert_cross_site_read_allowed(self):
        self.assertTrue(assert_device_access(self.expert, "EQ-MET-MILL-01")["cross_site"])

    def test_device_scope_denied(self):
        p = Principal("赵技师", "technician", "East_China",
                      device_ids=["EQ-PORT-CRANE-03"])
        with self.assertRaises(AccessDenied) as ctx:
            assert_device_access(p, "EQ-PORT-CRANE-09")
        self.assertEqual(ctx.exception.code, "DEVICE_SCOPE_DENIED")

    def test_technician_cannot_create_workorder(self):
        with self.assertRaises(AccessDenied) as ctx:
            assert_write(self.tech, "eam_create_workorder")
        self.assertEqual(ctx.exception.code, "WRITE_FORBIDDEN")
        self.assertFalse(can_write(self.tech, "eam_create_workorder")[0])

    def test_supervisor_write_allowed(self):
        self.assertTrue(assert_write(self.supervisor, "eam_create_workorder")["allowed"])

    def test_manager_cannot_write(self):
        m = Principal("钱管理", "manager", "East_China")
        with self.assertRaises(AccessDenied):
            assert_write(m, "eam_transition_status")

    def test_scada_whitelist(self):
        self.assertTrue(scada_allowed("/api/point_value/getValue/DP_X")[0])
        self.assertFalse(scada_allowed("/api/users/1")[0])
        self.assertFalse(scada_allowed("/api/admin/config", "POST")[0])
        self.assertFalse(scada_allowed("/api/point_value/getValue/DP_X", "DELETE")[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
