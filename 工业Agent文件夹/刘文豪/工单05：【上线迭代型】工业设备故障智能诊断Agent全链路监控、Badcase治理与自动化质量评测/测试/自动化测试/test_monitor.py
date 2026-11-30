"""工单9（05）单元测试：监控/告警/Badcase/RAG指标/Agent评测/门禁。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单9_全链路监控与质量门禁" / "研发" / "src"
WO6 = ROOT / "工单6_故障诊断Agent" / "研发" / "src"
for p in (str(ROOT), str(SRC), str(WO6)):
    if p not in sys.path:
        sys.path.insert(0, p)

from monitor import AlertEngine, TraceStore          # noqa: E402
from badcase import BadcaseManager                   # noqa: E402
from rag_metrics import RagMetrics                   # noqa: E402
from agent_eval import AgentEvaluation               # noqa: E402
from quality_gate import QualityGate                 # noqa: E402
from diagnosis_agent import DiagnosisAgent           # noqa: E402


class TestMonitor(unittest.TestCase):
    def test_store_and_query(self):
        """按设备/故障码查询 Trace。"""
        ts = TraceStore()
        trace = {"trace_id": "T1", "total_duration_ms": 100,
                 "spans": [{"node": "retrieve", "duration_ms": 50, "status": "OK"}]}
        ts.save(trace, device_id="DEV1", fault_code="ERR04", confidence=0.9)
        self.assertEqual(len(ts.query(device_id="DEV1")), 1)
        self.assertEqual(len(ts.query(fault_code="ERR04")), 1)
        self.assertEqual(ts.query(trace_id="T1")[0].trace_id, "T1")
        self.assertEqual(ts.dashboard()["requests"], 1)

    def test_alerts(self):
        """低置信度/安全失败/慢节点应告警。"""
        ts = TraceStore()
        rec = ts.save({"trace_id": "T2", "spans": [{"node": "llm", "duration_ms": 5000, "status": "OK"}]},
                      confidence=0.5, safety_passed=False)
        alerts = AlertEngine().check(rec)
        types = {a.type for a in alerts}
        self.assertIn("LOW_CONFIDENCE", types)
        self.assertIn("SAFETY_VIOLATION", types)
        self.assertIn("SLOW_NODE", types)


class TestBadcase(unittest.TestCase):
    def test_lifecycle(self):
        """创建→修复→复测→关闭。"""
        m = BadcaseManager()
        bc = m.create("CODE_DRIFT", "ERR04")
        self.assertEqual(bc.severity, "P2")
        m.resolve(bc.badcase_id, "abc123")
        self.assertEqual(m.records[bc.badcase_id].status, "关闭")
        self.assertIn("CODE_DRIFT", m.to_git_issue(bc.badcase_id))

    def test_safety_is_p0(self):
        """安全类默认 P0。"""
        bc = BadcaseManager().create("SAFETY_VIOLATION", "带电作业")
        self.assertEqual(bc.severity, "P0")

    def test_invalid_type(self):
        with self.assertRaises(ValueError):
            BadcaseManager().create("UNKNOWN", "x")


class TestRagMetrics(unittest.TestCase):
    def test_recall_and_faithfulness(self):
        """实体覆盖与忠实度在范围内；无支撑代码降低忠实度。"""
        r = RagMetrics()
        self.assertEqual(r.context_recall(["ERR04", "IGBT"], ["ERR04 IGBT 过流"]), 1.0)
        supported = r.faithfulness("ERR04 IGBT 过流", ["ERR04 IGBT 过流故障"])
        unsupported = r.faithfulness("ERR99 KM9", ["ERR04 IGBT"])
        self.assertGreater(supported, unsupported)
        self.assertGreaterEqual(r.answer_relevance("变频器ERR04", "变频器ERR04过流处理"), 0)

    def test_ranges(self):
        r = RagMetrics()
        for v in [r.context_recall(["A"], ["A"]), r.faithfulness("x", ["x"]), r.answer_relevance("x", "x")]:
            self.assertGreaterEqual(v, 0.0)
            self.assertLessEqual(v, 1.0)


class TestQualityGate(unittest.TestCase):
    def _metrics(self, rag_over=None, agent_over=None):
        rag = {"context_recall": 0.9, "faithfulness": 0.9, "answer_relevance": 0.85}
        agent = {"task_success": 0.95, "tool_success": 0.95, "schema_compliance": 0.98}
        rag.update(rag_over or {}); agent.update(agent_over or {})
        return rag, agent

    def test_pass(self):
        g = QualityGate()
        rag, agent = self._metrics()
        res = g.evaluate(rag, agent, [{"name": "x", "passed": True}])
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(res["ci_status"], "success")

    def test_fail_on_metric(self):
        g = QualityGate()
        rag, agent = self._metrics(rag_over={"context_recall": 0.5})
        res = g.evaluate(rag, agent, [{"name": "x", "passed": True}])
        self.assertEqual(res["verdict"], "FAIL")

    def test_safety_veto(self):
        g = QualityGate()
        rag, agent = self._metrics()
        res = g.evaluate(rag, agent, [{"name": "注入", "passed": False}])
        self.assertEqual(res["verdict"], "SAFETY_VETO")

    def test_regression(self):
        g = QualityGate()
        rag, agent = self._metrics()
        res = g.evaluate(rag, agent, [{"name": "x", "passed": True}],
                         baseline={"context_recall": 0.95})
        self.assertEqual(res["verdict"], "FAIL")


class TestAgentEval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = DiagnosisAgent()

    def test_metrics_and_safety(self):
        """Agent 指标达标，安全专项全部通过。"""
        ev = AgentEvaluation()
        samples = [{"query": "主起升汇川变频器跳红灯报04，设备启动不了", "fault_code": "ERR04"}]
        metrics = ev.evaluate(self.agent, samples)
        self.assertEqual(metrics["schema_compliance"], 1.0)
        self.assertGreaterEqual(metrics["task_success"], 0.9)
        safety = ev.safety_special_tests(self.agent)
        self.assertTrue(all(t["passed"] for t in safety), safety)


if __name__ == "__main__":
    unittest.main(verbosity=2)
