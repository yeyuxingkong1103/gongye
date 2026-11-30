"""工单7（03-4）单元测试：ERP/EAM/工单闭环/MCP/数据飞轮。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单7_智能工单与ERP_EAM闭环" / "研发" / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind.models import DiagnosisResult, WorkOrder, WorkOrderStatus   # noqa: E402
from erp_tool import ERPClient                                          # noqa: E402
from eam_tool import EAMTool                                            # noqa: E402
from workorder_service import WorkOrderService                          # noqa: E402
from mcp_registry import build_default_registry                         # noqa: E402
from knowledge_flywheel import KnowledgeFlywheel                        # noqa: E402

LOTO = {"step_order": 1, "is_safety_warning": True,
        "warning_source": "电气安全红线十条.md 第3条",
        "action": "【LOTO】停电→验电→放电→挂接地线→挂牌上锁"}


def make_diagnosis(part_no="SP-INV-IGBT-03") -> DiagnosisResult:
    return DiagnosisResult(
        fault_classification={"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                              "fault_code": "ERR04", "root_cause": [{"candidate": "IGBT异常", "status": "待检测确认"}]},
        confidence_score=0.88,
        evidence_sources=[{"source": "故障库/补充案例_起升变频器ERR04过流.md", "section": "案例51"}],
        repair_steps_with_safety=[LOTO, {"step_order": 2, "action": "摇表测绝缘"}],
        required_spares=[{"part_no": part_no, "part_name": "IGBT", "quantity": 1, "stock_status": "PENDING_CHECK"}],
        estimated_hours_and_level={"estimated_hours": 2.5, "urgency_level": "P1",
                                   "assignee_skill_required": "高压电工持证"},
    )


class TestERP(unittest.TestCase):
    def test_shortage_and_cross(self):
        """IGBT 本地 0 库存应缺件并有跨仓。"""
        r = asyncio.run(ERPClient().query("SP-INV-IGBT-03"))
        self.assertTrue(r.is_shortage)
        self.assertTrue(r.cross_warehouse)
        self.assertEqual(r.stock_data_status, "MOCK")

    def test_unknown_part(self):
        """未知备件返回 UNKNOWN 阻断。"""
        r = asyncio.run(ERPClient().query("NO-SUCH"))
        self.assertEqual(r.stock_data_status, "UNKNOWN")

    def test_fail_fallback(self):
        """ERP 故障降级为 UNKNOWN。"""
        r = asyncio.run(ERPClient(fail_mode=True).query("SP-INV-IGBT-03"))
        self.assertEqual(r.stock_data_status, "UNKNOWN")

    def test_transfer_draft(self):
        """缺件应生成调拨草稿。"""
        r = asyncio.run(ERPClient().query("SP-INV-IGBT-03"))
        drafts = ERPClient.transfer_draft([r])
        self.assertEqual(len(drafts), 1)
        self.assertTrue(drafts[0]["requires_approval"])


class TestEAM(unittest.TestCase):
    def test_qualification_filter(self):
        """无资质人员应被硬性排除。"""
        names = [c["name"] for c in EAMTool().match("高压电工持证", "East_China")]
        self.assertNotIn("王工", names)
        self.assertIn("张工", names)

    def test_state_machine(self):
        """合法流转成功，非法流转拒绝。"""
        eam = EAMTool()
        wo = WorkOrder("WO1", "DEV", "East_China", "fault", status=WorkOrderStatus.PENDING_CREATE.value)
        self.assertTrue(eam.transition(wo, WorkOrderStatus.PENDING_APPROVAL.value, "op"))
        self.assertFalse(eam.transition(wo, WorkOrderStatus.CLOSED.value, "op"))


class TestWorkOrderService(unittest.TestCase):
    def test_process_and_idempotent(self):
        """生成工单六要素映射，重复键幂等。"""
        svc = WorkOrderService()
        d = make_diagnosis()
        r1 = asyncio.run(svc.process(d, idempotency_key="KEY-1"))
        r2 = asyncio.run(svc.process(d, idempotency_key="KEY-1"))
        self.assertEqual(r1["workorder"]["workorder_id"], r2["workorder"]["workorder_id"])
        self.assertTrue(r2.get("idempotent"))
        self.assertEqual(r1["workorder"]["required_spares"][0]["part_no"], "SP-INV-IGBT-03")
        self.assertTrue(r1["shortage_alert"])

    def test_approval_flow(self):
        """未审批不派工，审批后派工。"""
        svc = WorkOrderService()
        r = asyncio.run(svc.process(make_diagnosis(), idempotency_key="KEY-2"))
        wid = r["workorder"]["workorder_id"]
        self.assertEqual(r["workorder"]["status"], WorkOrderStatus.PENDING_APPROVAL.value)
        self.assertIsNone(r["workorder"]["assignee"])
        ap = svc.approve(wid)
        self.assertTrue(ap.get("approved"))
        self.assertEqual(svc.get(wid)["status"], WorkOrderStatus.DISPATCHED.value)

    def test_erp_unknown_blocks_dispatch(self):
        """ERP 未知阻断自动派工。"""
        svc = WorkOrderService()
        r = asyncio.run(svc.process(make_diagnosis("NO-SUCH"), idempotency_key="KEY-3", approved=True))
        self.assertTrue(r["dispatch_blocked"])
        self.assertEqual(r["workorder"]["status"], WorkOrderStatus.PENDING_APPROVAL.value)


class TestMCP(unittest.TestCase):
    def test_tools_and_approval(self):
        """工具含三要素；写操作未审批被拦截。"""
        reg = build_default_registry(ERPClient())
        tools = {t["name"]: t for t in reg.list_tools()}
        self.assertIn("eam.create_and_dispatch", tools)
        self.assertTrue(all("inputSchema" in t for t in tools.values()))
        blocked = reg.call("eam.create_and_dispatch", {"workorder_id": "WO1"})
        self.assertEqual(blocked["error"], "APPROVAL_REQUIRED")
        ok = reg.call("eam.create_and_dispatch", {"workorder_id": "WO1"}, approved=True)
        self.assertTrue(ok["ok"])

    def test_dynamic_selection(self):
        """按意图动态选择工具。"""
        reg = build_default_registry(ERPClient())
        self.assertEqual(reg.select_tool("查询备件库存"), "erp.inventory")

    def test_readonly_call(self):
        """只读工具可直接调用。"""
        reg = build_default_registry(ERPClient())
        res = reg.call("erp.inventory", {"part_no": "SP-INV-IGBT-03"})
        self.assertTrue(res["ok"])


class TestFlywheel(unittest.TestCase):
    def setUp(self):
        self.fw = KnowledgeFlywheel()
        self.wo = WorkOrder("WO-FW", "EQ-PORT-CRANE-03", "East_China",
                            "主起升变频器过流故障", fault_code="ERR04",
                            status=WorkOrderStatus.CLOSED.value)
        self.fb = {"actual_fault": {"confirmed_root_cause": "IGBT模块热击穿"},
                   "repair_record": {"actual_steps": ["LOTO", "更换IGBT"], "actual_spares": ["SP-INV-IGBT-03"],
                                     "actual_hours": 3.0}}

    def test_publish_and_dedup(self):
        """发布成功；重复检测。"""
        r = self.fw.publish(self.wo, self.fb)
        self.assertEqual(r["status"], "PUBLISHED")
        self.assertEqual(self.fw.publish(self.wo, self.fb)["status"], "DUPLICATE")

    def test_regression_rollback(self):
        """回归失败应回滚。"""
        r = self.fw.publish(self.wo, self.fb, force_regression_fail=True)
        self.assertEqual(r["status"], "ROLLED_BACK")

    def test_missing_fields_rejected(self):
        """字段缺失进异常队列。"""
        r = self.fw.publish(self.wo, {"actual_fault": {}, "repair_record": {}})
        self.assertEqual(r["status"], "REJECTED")
        self.assertTrue(self.fw.exceptions)


if __name__ == "__main__":
    unittest.main(verbosity=2)
