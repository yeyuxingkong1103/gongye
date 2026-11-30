#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 研发模块自动化测试（unittest）。
覆盖 ROI 核算、资产盘点、黑话词典、接口契约四大模块的关键红线逻辑。

运行方式：
    python -m unittest discover -s 工单01_产业认知与架构规格书/03_测试

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

# 将 02_研发 目录加入导入路径，保证 discover 从任意工作目录均可跑通
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "02_研发"))

from contract_generator import ContractGenerator  # noqa: E402
from data_inventory import DataInventory  # noqa: E402
from roi_calculator import RoiCalculator, RoiMetric  # noqa: E402
from slang_dictionary import SlangDictionary  # noqa: E402


class RoiCalculatorTests(unittest.TestCase):
    """ROI 指标核算测试：验证 6 大指标、提升幅度与停机损失。"""

    def setUp(self) -> None:
        """每个用例创建独立计算器实例，避免状态污染。"""
        self.calc = RoiCalculator()

    def test_six_metrics_present(self) -> None:
        """应内置 6 大 ROI 指标。"""
        self.assertEqual(len(self.calc.metrics), 6)
        self.assertEqual(len(self.calc.summary_table()), 6)

    def test_mttr_improvement(self) -> None:
        """MTTR 7.8h→2.6h 提升应为 66.7%、缩短 5.2h。"""
        mttr = self.calc.metrics[1]
        imp = self.calc.improvement(mttr)
        self.assertAlmostEqual(imp["relative_pct"], 66.7, places=1)
        self.assertAlmostEqual(imp["delta"], 5.2, places=1)

    def test_unknown_metrics_flagged(self) -> None:
        """指标 4、6 必须显式标注 UNKNOWN（演示假设）。"""
        for idx in (3, 5):
            self.assertIn("UNKNOWN", self.calc.metrics[idx].source)

    def test_downtime_saving_range(self) -> None:
        """单次停机损失减少应为 7.8万–15.6万元。"""
        saving = self.calc.downtime_saving_per_incident()
        self.assertEqual(saving["saved_hours"], 5.2)
        self.assertEqual(saving["saving_low_yuan"], 78000.0)
        self.assertEqual(saving["saving_high_yuan"], 156000.0)

    def test_invalid_metric_raises(self) -> None:
        """非法基线（<=0）应抛 ValueError。"""
        with self.assertRaises(ValueError):
            self.calc.add_metric(RoiMetric("非法", 0, 1, "h", True, "test"))


class DataInventoryTests(unittest.TestCase):
    """资产盘点测试：验证 8 目录 17 文件与差异化处理要求。"""

    def setUp(self) -> None:
        self.inv = DataInventory()

    def test_eight_directories_seventeen_files(self) -> None:
        """应为 8 个目录、17 份核心文档。"""
        self.assertEqual(self.inv.total_directories(), 8)
        self.assertEqual(self.inv.total_files(), 17)

    def test_directory_pipeline(self) -> None:
        """故障库处理要求应包含五元组导入 Neo4j 与黑话提炼。"""
        reqs = self.inv.processing_pipeline("故障库")
        self.assertTrue(any("Neo4j" in r for r in reqs))
        self.assertTrue(any("黑话" in r for r in reqs))

    def test_unknown_statement(self) -> None:
        """导出 JSON 必须包含 UNKNOWN 声明。"""
        self.assertIn("UNKNOWN", self.inv.to_json()["unknown_statement"])


class SlangDictionaryTests(unittest.TestCase):
    """黑话词典测试：验证 ≥30 组、精确/反查与未命中不编造。"""

    def setUp(self) -> None:
        self.dict = SlangDictionary()

    def test_at_least_thirty_entries(self) -> None:
        """词典条目数应 ≥30（实际 35）。"""
        self.assertGreaterEqual(self.dict.count(), 30)

    def test_original_examples(self) -> None:
        """工单原文 4 组示例必须存在且映射正确。"""
        hit = self.dict.lookup("接变频器跳红灯报04")
        self.assertIsNotNone(hit)
        self.assertEqual(hit.code, "ERR04")  # type: ignore[union-attr]

    def test_by_code_positive(self) -> None:
        """按 ERR04 反查应命中至少一组。"""
        self.assertGreaterEqual(len(self.dict.by_code("ERR04")), 1)

    def test_lookup_miss_returns_none(self) -> None:
        """未收录黑话必须返回 None（禁止编造映射）。"""
        self.assertIsNone(self.dict.lookup("完全不存在的黑话XYZ"))


class ContractGeneratorTests(unittest.TestCase):
    """接口契约测试：验证 4 接口、置信度路由、LOTO 与 ERP 红线。"""

    def setUp(self) -> None:
        self.gen = ContractGenerator()

    def test_four_contracts(self) -> None:
        """应包含 4 个核心接口契约且方法/路径齐全。"""
        self.assertEqual(len(self.gen.list_contracts()), 4)
        self.assertEqual(self.gen.get_contract("eam_workorder")["method"], "POST")

    def test_confidence_routing(self) -> None:
        """0.62 转人工，0.92 自动派工，0.75 边界自动派工。"""
        self.assertEqual(self.gen.build_confidence_route(0.62), "MANUAL_REVIEW")
        self.assertEqual(self.gen.build_confidence_route(0.92), "AUTO_DISPATCH")
        self.assertEqual(self.gen.build_confidence_route(0.75), "AUTO_DISPATCH")

    def test_invalid_confidence_raises(self) -> None:
        """置信度超出 [0,1] 应抛 ValueError。"""
        with self.assertRaises(ValueError):
            self.gen.build_confidence_route(1.2)

    def test_eam_loto_redline(self) -> None:
        """EAM 工单缺少 LOTO 安全首步应判不合格。"""
        payload = {
            "fault_classification": {}, "confidence_score": 0.92,
            "evidence_sources": [], "required_spares": [], "estimated_hours_and_level": {},
            "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": False,
                                          "action": "直接带电检查"}],
        }
        result = self.gen.validate_eam_payload(payload)
        self.assertFalse(result["valid"])
        self.assertFalse(result["loto_ok"])

    def test_eam_loto_pass(self) -> None:
        """合规 LOTO 首步 + 高置信度应通过校验并自动派工。"""
        payload = {
            "fault_classification": {}, "confidence_score": 0.92,
            "evidence_sources": [], "required_spares": [], "estimated_hours_and_level": {},
            "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": True,
                                          "action": "执行 LOTO：断电、挂牌、验电、放电、接地"}],
        }
        result = self.gen.validate_eam_payload(payload)
        self.assertTrue(result["valid"])
        self.assertEqual(result["route"], "AUTO_DISPATCH")

    def test_erp_shortage_redline(self) -> None:
        """local_stock=0 且 is_shortage=true 应触发跨仓调拨。"""
        result = self.gen.evaluate_erp_stock({"part_no": "SP-INV-FUSE-01", "local_stock": 0, "is_shortage": True})
        self.assertTrue(result["spare_alert"])
        self.assertIn("跨仓调拨", result["action"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
