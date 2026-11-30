import asyncio
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jsonschema import validate

from app import core, feedback, memory, workflow


class ClosedLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=core.ROOT / "work")
        self.patcher = patch.object(core, "RUNTIME", Path(self.tmp.name))
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def diagnosis(self):
        return asyncio.run(core.diagnose("案例 04｜电机轴承温度高", "EQ-TEST-CLOSED"))

    def test_schema_and_feedback_expert_cycle(self):
        diagnosis = self.diagnosis()
        validate(diagnosis, json.loads((core.ROOT / "contracts/diagnosis.schema.json").read_text("utf-8")))
        order = core.create_workorder(diagnosis)
        order = core.approve_workorder(
            order["workorder_id"], "supervisor", "maintenance_supervisor", "approve", site_id="East_China"
        )
        self.assertEqual(order["status"], "DISPATCHED_SIMULATED")
        tech = {"username": "technician", "role": "technician", "site_id": "East_China"}
        expert = {"username": "expert", "role": "expert_reviewer", "site_id": "East_China"}
        order = feedback.transition(order["workorder_id"], "start", tech, {})
        order = feedback.transition(
            order["workorder_id"],
            "feedback",
            tech,
            {
                "confirmed_root_cause": "模拟核查，电话13800138000",
                "actual_steps": "模拟完成安全流程",
                "actual_hours": 1.5,
                "trial_result": "模拟试运行通过",
            },
        )
        self.assertNotIn("13800138000", str(order["feedback"]))
        with self.assertRaises(PermissionError):
            feedback.transition(order["workorder_id"], "review", tech, {"decision": "approve"})
        order = feedback.transition(
            order["workorder_id"],
            "review",
            expert,
            {"decision": "approve", "note": "仅测试流程，不代表工业专家签核"},
        )
        self.assertEqual(order["status"], "CLOSED")
        candidates = core.read_jsonl(core.RUNTIME / "knowledge_candidates.jsonl")
        self.assertEqual(candidates[0]["publish_status"], "PENDING_REGRESSION")
        self.assertTrue(
            (core.RUNTIME / "knowledge_snapshots" / candidates[0]["candidate_id"] / "chunks.jsonl").exists()
        )
        validate(order, json.loads((core.ROOT / "contracts/workorder.schema.json").read_text("utf-8")))

    def test_unknown_codes_and_evidence_flag_tampering(self):
        diagnosis = asyncio.run(core.diagnose("变频器ERR99报警", "EQ-TEST"))
        self.assertTrue(diagnosis["evidence_gap"])
        diagnosis["evidence_gap"] = False
        with self.assertRaises(ValueError):
            core.create_workorder(diagnosis)

    def test_concurrent_draft_is_idempotent(self):
        diagnosis = self.diagnosis()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            orders = list(pool.map(lambda _: core.create_workorder(diagnosis), range(20)))
        self.assertEqual(len({o["workorder_id"] for o in orders}), 1)
        self.assertEqual(len(core.read_jsonl(core.RUNTIME / "workorders.jsonl")), 1)

    def test_memory_expiry_scope_dedupe_and_provenance(self):
        with self.assertRaises(ValueError):
            memory.remember("long_term", "EQ", "S", {}, "")
        record = memory.remember("short_term", "EQ", "S", {"a": 1}, "TRACE-1", 60)
        memory.remember("short_term", "EQ", "S", {"a": 1}, "TRACE-1", 60)
        self.assertEqual(len(memory.recall("EQ", "short_term", "S")), 1)
        self.assertEqual(memory.recall("EQ", "short_term", "S")[0]["source_id"], "TRACE-1")
        self.assertEqual(memory.recall("EQ", "short_term", "OTHER"), [])
        memory.remember("episodic", "EQ", None, {}, record["memory_id"], -1)
        self.assertEqual(memory.recall("EQ", "episodic"), [])

    def test_cross_site_and_cancellation_controls(self):
        order = core.create_workorder(self.diagnosis())
        with self.assertRaises(PermissionError):
            core.approve_workorder(
                order["workorder_id"],
                "supervisor",
                "maintenance_supervisor",
                "approve",
                site_id="South_China",
            )
        tech = {"username": "technician", "role": "technician", "site_id": "East_China"}
        order = feedback.transition(order["workorder_id"], "edit", tech, {"operator_note": "补充现场情况"})
        self.assertEqual(order["operator_note"], "补充现场情况")
        order = feedback.transition(order["workorder_id"], "cancel", tech, {})
        self.assertEqual(order["status"], "CANCELLED")

    def test_corrupt_jsonl_does_not_silently_disappear(self):
        path = core.RUNTIME / "broken.jsonl"
        path.write_text("{broken}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "broken.jsonl:1"):
            core.read_jsonl(path)

    def test_budget_exhaustion_stops_workflow(self):
        with self.assertRaises(RuntimeError):
            workflow.advance({"steps": 20, "tool_calls": 0}, "test")
        with self.assertRaises(RuntimeError):
            workflow.advance({"steps": 0, "tool_calls": 15}, "test", tool_calls=16)

    def test_real_stdio_dynamic_discovery_and_invalid_json(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "scada_get_point", "arguments": {"xid": "NOT_CONFIGURED"}},
            },
        ]
        wire = "invalid-json\n" + "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, str(core.ROOT / "mcp_server/server.py")],
            input=wire,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            cwd=core.ROOT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertIn("error", replies[0])
        self.assertEqual(len(replies[2]["result"]["tools"]), 3)
        value = json.loads(replies[3]["result"]["content"][0]["text"])
        self.assertEqual(value["quality"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
