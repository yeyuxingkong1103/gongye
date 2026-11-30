"""工单01 单元测试：六要素契约、黑话映射、LOTO 安全、数据盘点。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单1_产业认知与架构规格" / "研发" / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from pydantic import ValidationError                              # noqa: E402
from schema_contracts import (                                    # noqa: E402
    DiagnosisPayload, ERPInventoryResponse, EAMCreateAndDispatchRequest, load_example,
)
from jargon_map import JargonMapper                               # noqa: E402
from safety_rules import SafetyRuleEngine                         # noqa: E402
from data_inventory import DataInventory                          # noqa: E402


class TestContracts(unittest.TestCase):
    """六要素 Schema 校验。"""

    def test_example_valid(self):
        """示例载荷应通过校验且六要素齐全。"""
        payload = load_example()
        self.assertEqual(payload.missing_elements(), [])
        self.assertAlmostEqual(payload.confidence_score, 0.82)

    def test_confidence_out_of_range(self):
        """置信度越界应触发校验错误。"""
        with self.assertRaises(ValidationError):
            DiagnosisPayload(fault_classification={"device_id": "x", "fault_type": "y"},
                             confidence_score=1.5, estimated_hours_and_level={"estimated_hours": 1})

    def test_human_review_threshold(self):
        """置信度 <0.75 需人工审核。"""
        self.assertFalse(load_example().needs_human_review())
        low = load_example().model_copy(update={"confidence_score": 0.5})
        self.assertTrue(low.needs_human_review())

    def test_missing_elements_detected(self):
        """缺证据/备件应被识别为缺要素。"""
        p = load_example().model_copy(update={"evidence_sources": [], "required_spares": []})
        self.assertIn("evidence_sources", p.missing_elements())
        self.assertIn("required_spares", p.missing_elements())

    def test_erp_shortage_alert(self):
        """本地 0 库存且缺件应触发预警。"""
        r = ERPInventoryResponse(part_no="SP-INV-IGBT-03", name="IGBT", local_stock=0,
                                 safety_stock=2, is_shortage=True)
        self.assertTrue(r.shortage_alert())
        r2 = ERPInventoryResponse(part_no="P", name="N", local_stock=5,
                                  safety_stock=2, is_shortage=False)
        self.assertFalse(r2.shortage_alert())

    def test_eam_flatten(self):
        """EAM 请求可展平为六字段 JSON。"""
        req = EAMCreateAndDispatchRequest(site_id="East_China", diagnosis=load_example())
        data = req.to_eam_json()
        for key in ["fault_classification", "confidence_score", "evidence_sources",
                    "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"]:
            self.assertIn(key, data)


class TestJargon(unittest.TestCase):
    """黑话映射与代码保留。"""

    def test_normalize_err04(self):
        """跳红灯报04 应改写为过流术语并保留 ERR04。"""
        m = JargonMapper()
        res = m.normalize("汇川变频器跳红灯报04，设备启动不了")
        self.assertIn("ERR04", res["codes"])
        self.assertTrue(any("过电流" in j["term"] for j in res["matched_jargon"]))

    def test_code_preserved(self):
        """原始代码在改写后必须保留（双向校验）。"""
        m = JargonMapper()
        q = "PLC从站BF红灯闪烁掉线"
        self.assertTrue(m.ensure_code_preserved(q, m.normalize(q)["standardized"]))

    def test_extract_codes(self):
        """多个工业代码应被正确抽取去重。"""
        codes = JargonMapper.extract_codes("ERR04 与 KM1、QF2 同时报警，BF红灯")
        for c in ["ERR04", "KM1", "QF2", "BF"]:
            self.assertIn(c, codes)


class TestSafety(unittest.TestCase):
    """LOTO 安全红线校验。"""

    def test_good_steps_pass(self):
        """含完整 LOTO 且置顶的步骤应通过。"""
        engine = SafetyRuleEngine()
        steps = [{"step_order": 1, "is_safety_warning": True,
                  "action": "【LOTO】停电→验电→放电→挂接地线→挂牌上锁，母线电压<36V 开盖"},
                 {"step_order": 2, "action": "摇表测电缆绝缘"}]
        self.assertTrue(engine.check_steps(steps)["passed"])

    def test_bad_steps_fail(self):
        """带电拆铜排应判定不合格。"""
        engine = SafetyRuleEngine()
        res = engine.check_steps([{"step_order": 1, "action": "打开柜门带电拆卸变频器输出铜排"}])
        self.assertFalse(res["passed"])
        self.assertIn("LOTO", engine.format_refusal(res) + " ".join(res["issues"]))

    def test_forbidden_pattern(self):
        """出现"带电作业"应被拦截。"""
        engine = SafetyRuleEngine()
        res = engine.check_steps([{"step_order": 1, "action": "允许带电作业快速处理"}])
        self.assertFalse(res["passed"])

    def test_rules_loaded(self):
        """应解析出 10 条安全红线。"""
        self.assertGreaterEqual(len(SafetyRuleEngine().rules), 10)


class TestInventory(unittest.TestCase):
    """数据资产盘点。"""

    def test_inventory(self):
        """应盘点出 8+ 个分类、19+ 份文档。"""
        s = DataInventory().summary()
        self.assertGreaterEqual(s["category_count"], 8)
        self.assertGreaterEqual(s["file_count"], 19)
        self.assertGreater(s["total_bytes"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
