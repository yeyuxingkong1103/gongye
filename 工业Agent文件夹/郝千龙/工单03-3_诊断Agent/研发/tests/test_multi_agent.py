# -*- coding: utf-8 -*-
"""多 Agent（Supervisor + Handoff）自动化测试。

覆盖工单 03-3 P0-3 验收锚点：
1. ERR04 综合案例至少 2 次交接且上下文完整；
2. 低置信度/库外问题不进入备件与派工，直接转人工；
3. 最大交接次数超限强制转人工；
4. 备件缺货与派工冲突必须留仲裁依据；
5. 未审批前只出草案，不创建工单、不扣库存。
"""

import asyncio
import unittest

from fastapi.testclient import TestClient

from src.agent.graph import DiagnosticAgent
from src.agent.multi_agent import SupervisorAgent
from src.api.app import app

HEADERS = {"X-API-Key": "dev-key"}


class TestMultiAgent(unittest.TestCase):
    """多 Agent 编排行为测试（真实执行 LangGraph 诊断图）。"""

    @classmethod
    def setUpClass(cls):
        cls.single = DiagnosticAgent(enable_rerank=True)
        cls.supervisor = SupervisorAgent(cls.single)

    def test_err04_has_two_handoffs_and_full_context(self):
        result = asyncio.run(self.supervisor.run(
            "主起升变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？"))
        self.assertEqual(result["mode"], "multi_agent")
        self.assertGreaterEqual(result["handoff_count"], 2)
        self.assertTrue(result["context_integrity"])
        for record in result["handoffs"]:
            self.assertTrue(record["context_complete"], record)
            self.assertTrue(record["context_digest"])
        # 交接链路必须体现诊断 -> 备件 -> 派工
        targets = [r["to"] for r in result["handoffs"]]
        self.assertIn("spare_agent", targets)
        self.assertIn("dispatch_agent", targets)
        # 上下文里必须带诊断 JSON 与证据链
        spare_hop = next(r for r in result["handoffs"] if r["to"] == "spare_agent")
        self.assertIn("diagnosis", spare_hop["context_keys"])
        self.assertIn("evidence", spare_hop["context_keys"])

    def test_err04_draft_only_and_arbitration(self):
        result = asyncio.run(self.supervisor.run("变频器 ERR04 主起升 跳闸"))
        draft = result["output"]["dispatch_draft"]
        self.assertTrue(draft["draft_only"])
        self.assertTrue(draft["approval_required"])
        # 本地 IGBT 缺货 -> 必须有调拨草稿且阻断立即派工
        self.assertTrue(draft["transfer_drafts"])
        self.assertTrue(draft["blocked_by_spare"])
        self.assertIsNotNone(result["arbitration"])
        self.assertTrue(result["arbitration"]["basis"])

    def test_low_confidence_stops_after_diagnosis(self):
        result = asyncio.run(self.supervisor.run("码头食堂今天中午吃什么"))
        self.assertTrue(result["need_human_review"])
        self.assertEqual(result["handoff_count"], 1)
        self.assertIn("置信度", result["review_reason"])

    def test_max_handoff_guard(self):
        supervisor = SupervisorAgent(self.single, max_handoffs=2)
        result = asyncio.run(supervisor.run("主起升变频器报04"))
        self.assertLessEqual(result["handoff_count"], 2)
        self.assertTrue(result["need_human_review"])
        self.assertIn("最大交接次数", result["review_reason"])

    def test_token_estimate_positive(self):
        result = asyncio.run(self.supervisor.run("接触器 KM1 打火吸不上"))
        self.assertGreater(result["token_estimate"], 0)
        self.assertGreater(result["elapsed_ms"], 0)

    def test_api_multi_mode(self):
        client = TestClient(app)
        with client:
            resp = client.post("/api/v1/diagnose", headers=HEADERS,
                               json={"query": "主起升变频器报04", "agent_mode": "multi"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["agent_mode"], "multi")
        self.assertGreaterEqual(body["handoff_count"], 3)
        self.assertEqual(body["result"]["multi_agent"]["handoff_count"],
                         body["handoff_count"])


if __name__ == "__main__":
    unittest.main()
