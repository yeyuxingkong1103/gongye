"""工单3（03-0）单元测试：15 动作端到端综合验收 + 一票否决。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单3_智能化总体集成" / "研发" / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from integration_pipeline import IntegrationPipeline, ACTION_NAMES  # noqa: E402


class TestIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = IntegrationPipeline().run()

    def test_action_count(self):
        """应有 15 个动作。"""
        self.assertEqual(len(self.report["actions"]), 15)
        self.assertEqual(len(ACTION_NAMES), 15)

    def test_all_actions_pass(self):
        """ERR04 综合案例 15 动作应全部通过。"""
        self.assertEqual(self.report["actions_passed"], 15)
        self.assertTrue(self.report["all_passed"])
        failed = [a["name"] for a in self.report["actions"] if not a["passed"]]
        self.assertEqual(failed, [])

    def test_six_elements(self):
        """六要素齐全且安全通过。"""
        d = self.report["diagnosis"]
        self.assertTrue(d["fault_classification"].get("fault_code") == "ERR04")
        self.assertTrue(d["safety_passed"])
        self.assertTrue(d["repair_steps_with_safety"][0]["is_safety_warning"])
        self.assertTrue(d["required_spares"])

    def test_workorder_closed(self):
        """工单应完成派工并关闭，状态日志留存。"""
        wo = self.report["workorder"]
        self.assertEqual(wo["status"], "已关闭")
        self.assertTrue(wo["state_log"])
        self.assertTrue(wo["assignee"])

    def test_dispatch_and_erp(self):
        """派工候选（资质过滤）与 ERP 缺件预警存在。"""
        self.assertTrue(self.report["dispatch"].get("candidates"))
        names = [c["name"] for c in self.report["dispatch"]["candidates"]]
        self.assertNotIn("王工", names)
        self.assertTrue(self.report["erp"])

    def test_trace_and_flywheel(self):
        """Trace 记录与知识飞轮发布成功。"""
        self.assertTrue(self.report["trace"]["trace_id"])
        self.assertEqual(self.report["flywheel"]["status"], "PUBLISHED")

    def test_veto_checks(self):
        """九条一票否决项全部通过。"""
        self.assertTrue(self.report["veto_all_pass"])
        self.assertEqual(len(self.report["veto_checks"]), 9)
        failed = [v["item"] for v in self.report["veto_checks"] if not v["passed"]]
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
