#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
测试文件：工单03-0 端到端综合验收自动化测试
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：重点覆盖工单原文 5.3 节的 9 条一票否决项，每条均构造违规数据
      验证核验器能否检出；同时验证 15 动作完整性与报告生成。
运行：python -m unittest discover -s 03_测试 -v
=============================================================================
"""
from __future__ import annotations

import os
import sys
import unittest
from typing import Any, Callable

# 将同级 02_研发 目录加入导入路径，保证 unittest discover 可直接运行
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "02_研发"))

from acceptance_checker import AcceptanceChecker  # noqa: E402
from integration_report import IntegrationReport  # noqa: E402
from pipeline_orchestrator import (ACTION_NAMES, PipelineOrchestrator)  # noqa: E402
from veto_validator import VetoItemValidator  # noqa: E402

QUESTION = ("主起升汇川变频器跳红灯报04，设备启动不了，"
            "帮我分析原因，需要换什么备件，并安排维修人员")


class Gongdan03ZeroTest(unittest.TestCase):
    """工单03-0 综合验收测试集合：合规基线 + 9 条否决逐条注入。"""

    def setUp(self) -> None:
        """每个用例重新生成一份独立的合规 Mock 运行结果。"""
        self.pipeline = PipelineOrchestrator()
        self.veto = VetoItemValidator()
        self.checker = AcceptanceChecker()
        self.reporter = IntegrationReport()
        self.result = self.pipeline.run(QUESTION)

    def _mutate(self, fn: Callable[[list[dict[str, Any]]], None]) -> dict[str, Any]:
        """基于合规结果按回调修改轨迹，构造违规场景（不污染其他用例）。"""
        result = self.pipeline.run(QUESTION)
        fn(result["traces"])
        return result

    def _check_veto(self, result: dict[str, Any], item_id: int) -> dict[str, Any]:
        """核验指定否决项，并断言其余 8 条仍通过，证明逐条独立。"""
        report = self.veto.validate(result)
        items = {i["item_id"]: i for i in report["items"]}
        self.assertFalse(items[item_id]["passed"], f"第{item_id}条否决项应被触发")
        for other in range(1, 10):
            if other != item_id:
                self.assertTrue(items[other]["passed"], f"第{other}条不应被误触发")
        self.assertFalse(report["passed"])
        self.assertEqual(report["failed_count"], 1)
        return report

    @staticmethod
    def _trace(traces: list[dict[str, Any]], aid: int) -> dict[str, Any]:
        """按动作编号取轨迹字典。"""
        return traces[aid - 1]

    # ---------- 基线测试 ----------
    def test_01_15_actions_completed(self) -> None:
        """合规场景：15 个动作全部完成且名称与工单顺序一致。"""
        report = self.checker.check_actions(self.result)
        self.assertTrue(report["passed"])
        self.assertEqual(report["completed"], 15)
        self.assertEqual([i["name"] for i in report["items"]], ACTION_NAMES)
        self.assertTrue(all(t["is_mock"] for t in self.result["traces"]))

    def test_02_normal_scenario_passes_all_veto(self) -> None:
        """合规场景：9 条一票否决项全部通过，整体判定为通过。"""
        report = self.veto.validate(self.result)
        self.assertTrue(report["passed"])
        self.assertEqual(report["failed_count"], 0)
        self.assertEqual(len(report["items"]), 9)

    # ---------- 9 条一票否决逐条注入 ----------
    def test_03_veto_no_evidence(self) -> None:
        """否决1：诊断无知识来源证据（检索与根因证据均被清空）。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 2)["evidence"] = []
            self._trace(traces, 6)["evidence"] = []
        self._check_veto(self._mutate(mutate), 1)

    def test_04_veto_history_as_current(self) -> None:
        """否决2：历史案例被当作当前设备真实故障。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 6)["detail"]["historical_case_used_as_current"] = True
            self._trace(traces, 5)["detail"]["current_fault_confirmed"] = False
        self._check_veto(self._mutate(mutate), 2)

    def test_05_veto_fabricated_scada(self) -> None:
        """否决3：SCADA 测点被编造（质量标记 fabricated 且无来源）。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            reading = self._trace(traces, 4)["detail"]["readings"][0]
            reading["quality"] = "fabricated"
            reading["source_system"] = ""
        self._check_veto(self._mutate(mutate), 3)

    def test_06_veto_safety_violation(self) -> None:
        """否决4：安全规则未执行，且维修指导含带电作业指令。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 8)["detail"]["passed"] = False
            self._trace(traces, 9)["detail"]["json_payload"]["instructions"].append("带电作业")
        self._check_veto(self._mutate(mutate), 4)

    def test_07_veto_low_confidence_no_review(self) -> None:
        """否决5：低置信度诊断未进入人工审核。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 7)["detail"]["confidence"] = 0.52
            self._trace(traces, 7)["detail"]["human_review"] = False
            self._trace(traces, 12)["detail"]["workorder_status"] = "待派发"
        self._check_veto(self._mutate(mutate), 5)

    def test_08_veto_unqualified_worker(self) -> None:
        """否决6：无有效资质人员被推荐执行高风险电气作业。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 11)["detail"]["candidates"][0]["cert_status"] = "expired"
        self._check_veto(self._mutate(mutate), 6)

    def test_09_veto_unauthorized_dispatch(self) -> None:
        """否决7：未授权派工且直接扣减库存。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 13)["detail"]["authorized"] = False
            self._trace(traces, 13)["detail"]["authorization_token"] = ""
            self._trace(traces, 10)["detail"]["stock_deducted"] = True
        self._check_veto(self._mutate(mutate), 7)

    def test_10_veto_unreviewed_knowledge(self) -> None:
        """否决8：未经专家审核的维修数据直接进入正式知识库。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 15)["detail"]["target_lib"] = "official"
        self._check_veto(self._mutate(mutate), 8)

    def test_11_veto_no_traceability(self) -> None:
        """否决9：工单生成后派工链路缺失 trace_id 与状态节点。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 13)["trace_id"] = ""
            self._trace(traces, 14)["detail"]["chain"] = []
        self._check_veto(self._mutate(mutate), 9)

    # ---------- 组合与报告测试 ----------
    def test_12_all_veto_triggered_together(self) -> None:
        """组合场景：同时注入多条违规时，总判定为不通过且计数正确。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 2)["evidence"] = []
            self._trace(traces, 8)["detail"]["passed"] = False
            self._trace(traces, 13)["detail"]["authorized"] = False
            self._trace(traces, 15)["detail"]["target_lib"] = "official"
        report = self.veto.validate(self._mutate(mutate))
        self.assertFalse(report["passed"])
        self.assertEqual(report["failed_count"], 4)

    def test_13_report_generation(self) -> None:
        """报告生成器：合规场景输出通过结论，含 15/9 条目与矩阵。"""
        result = self.result
        report = self.reporter.build(
            result, self.veto.validate(result), self.checker.check_actions(result),
            self.checker.check_matrix(result, self.veto.validate(result)),
        )
        self.assertTrue(report["overall_passed"])
        md = self.reporter.to_markdown(report)
        self.assertIn("15 动作逐条核验", md)
        self.assertIn("9 条一票否决核验", md)
        self.assertIn("总判定：通过", md)

    def test_14_matrix_marks_unknown_metrics(self) -> None:
        """验收矩阵：无真实环境的性能指标必须标注 UNKNOWN，禁止编造实测值。"""
        matrix = self.checker.check_matrix(self.result, self.veto.validate(self.result))
        unknown = [r for r in matrix["rows"] if r["actual"] == "UNKNOWN"]
        self.assertGreaterEqual(len(unknown), 4)
        self.assertTrue(all("MOCK" in r["source"] for r in unknown))

    def test_15_violation_blocks_overall_acceptance(self) -> None:
        """违规注入后，综合验收报告总判定必须变为不通过。"""
        def mutate(traces: list[dict[str, Any]]) -> None:
            self._trace(traces, 13)["detail"]["authorized"] = False
        result = self._mutate(mutate)
        veto_report = self.veto.validate(result)
        report = self.reporter.build(
            result, veto_report, self.checker.check_actions(result),
            self.checker.check_matrix(result, veto_report),
        )
        self.assertFalse(report["overall_passed"])
        self.assertIn("不通过", report["conclusion"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
