# -*- coding: utf-8 -*-
"""工单状态机、幂等、派工与知识飞轮测试。"""

import unittest
import uuid
from unittest.mock import patch

from src.workorder.dispatcher import DispatchEngine
from src.workorder.flywheel import FeedbackFlywheel
from src.workorder.service import WorkOrderService


def _diagnosis(trace_id="trace-test-001"):
    return {
        "trace_id": trace_id,
        "confidence_score": 0.9,
        "fault_classification": {
            "device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器 ERR04 过电流",
            "fault_code": "ERR04", "root_cause": [{"candidate": "IGBT 击穿", "status": "待检测确认"}],
        },
        "repair_steps_with_safety": [
            {"step_order": 1, "is_safety_warning": True,
             "action": "停电验电放电接地挂牌上锁", "requires_approval": True},
            {"step_order": 2, "is_safety_warning": False, "action": "测量绝缘电阻"},
        ],
        "required_spares": [{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT模块",
                             "quantity": 1, "stock_status": "PENDING_CHECK"}],
        "estimated_hours_and_level": {"estimated_hours": 3.0, "urgency_level": "P1",
                                      "assignee_skill_required": "高压电工持证"},
        "safety_check": {"high_risk": True, "passed": True},
    }


class TestDispatchEngine(unittest.TestCase):
    """硬性过滤与加权评分。"""

    def test_hard_filter(self):
        engine = DispatchEngine()
        workorder = {"site_id": "East_China", "required_skill": "高压电工持证", "high_risk": True}
        techs = [
            {"tech_id": "T1", "name": "A", "site": "East_China", "skills": ["高压电工持证"],
             "experience_years": 5, "current_load": 1, "max_load": 5, "on_shift": True},
            {"tech_id": "T2", "name": "B", "site": "East_China", "skills": ["低压电工"],
             "experience_years": 8, "current_load": 1, "max_load": 5, "on_shift": True},
            {"tech_id": "T3", "name": "C", "site": "South_China", "skills": ["高压电工持证"],
             "experience_years": 9, "current_load": 0, "max_load": 5, "on_shift": True},
        ]
        result = engine.rank(techs, workorder)
        self.assertEqual(result["recommended"]["tech_id"], "T1")
        self.assertEqual(len(result["rejected"]), 2)
        self.assertTrue(result["requires_approval"])


class TestWorkOrderService(unittest.TestCase):
    """工单创建/审批/状态流转。"""

    @classmethod
    def setUpClass(cls):
        cls.service = WorkOrderService()

    def test_create_and_idempotent(self):
        import asyncio
        trace = f"trace-wo-{uuid.uuid4().hex[:8]}"
        first = asyncio.run(self.service.create(_diagnosis(trace), "EQ-PORT-CRANE-03",
                                                "East_China", "主管A"))
        second = asyncio.run(self.service.create(_diagnosis(trace), "EQ-PORT-CRANE-03",
                                                 "East_China", "主管A"))
        self.assertTrue(first["ok"])
        self.assertFalse(first["idempotent"])
        self.assertTrue(second["idempotent"])
        self.assertEqual(first["workorder_id"], second["workorder_id"])
        self.assertIn(first["status"], ("待审批", "已派工"))
        self.assertTrue(first["inventory"]["allow_auto_dispatch"] is not None)

    def test_illegal_transition(self):
        import asyncio
        created = asyncio.run(self.service.create(_diagnosis(f"trace-wo-{uuid.uuid4().hex[:8]}"),
                                                  "EQ-PORT-CRANE-03", "East_China", "主管A"))
        wo = created["workorder_id"]
        illegal = self.service.transition(wo, "已闭环", "主管A", "supervisor")
        self.assertFalse(illegal["ok"])
        self.assertIn("非法状态流转", illegal["error"])

    def test_manager_approve_and_flow(self):
        import asyncio
        created = asyncio.run(self.service.create(_diagnosis(f"trace-wo-{uuid.uuid4().hex[:8]}"),
                                                  "EQ-PORT-CRANE-03", "East_China", "主管A"))
        wo = created["workorder_id"]
        denied = asyncio.run(self.service.approve_and_dispatch(wo, "技师B", "technician"))
        self.assertFalse(denied["ok"])
        approved = asyncio.run(self.service.approve_and_dispatch(wo, "主管A", "supervisor"))
        if approved["ok"]:
            self.assertEqual(approved["status"], "已派工")
            for target in ("维修中", "待验收", "已闭环"):
                step = self.service.transition(wo, target, "主管A", "supervisor")
                self.assertTrue(step["ok"], step)

    def test_validation_missing_fields(self):
        bad = {"trace_id": "x", "fault_classification": {}, "repair_steps_with_safety": []}
        missing = self.service.validate(bad)
        self.assertTrue(missing)


class TestFlywheel(unittest.TestCase):
    """知识飞轮：待审核 → 专家审核 → 版本递增 → 回滚。"""

    @classmethod
    def setUpClass(cls):
        cls.flywheel = FeedbackFlywheel()

    def test_submit_and_permission(self):
        diag = _diagnosis("trace-fw-1")
        token = uuid.uuid4().hex[:6]
        result = self.flywheel.submit("WO-TEST-FW", diag, "技师A",
                                      f"IGBT 模块过热击穿-{token}", f"更换 IGBT 并清洗风道-{token}",
                                      ["SP-INV-IGBT-03"])
        self.assertTrue(result["ok"])
        proposal_id = result["proposal_id"]
        denied = self.flywheel.review(proposal_id, "技师A", "technician", True)
        self.assertFalse(denied["ok"])
        with patch.object(self.flywheel, "_snapshot"), \
                patch.object(self.flywheel, "_append_knowledge"), \
                patch.object(self.flywheel, "_ingest_to_index"):
            approved = self.flywheel.review(proposal_id, "专家A", "expert", True, "确认有效")
        self.assertTrue(approved["ok"])
        self.assertEqual(approved["status"], "APPROVED")
        self.assertTrue(approved["version"].startswith("v"))
        rollback = self.flywheel.rollback("v0.0", "管理员", "admin")
        self.assertFalse(rollback["ok"])       # 不存在的快照不可回滚


if __name__ == "__main__":
    unittest.main()
