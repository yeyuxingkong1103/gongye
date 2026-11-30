#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-0 综合验收演示入口，串联编排器/核验器/报告生成器
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
=============================================================================
"""
from __future__ import annotations

import os
from typing import Any

from acceptance_checker import AcceptanceChecker
from integration_report import IntegrationReport
from pipeline_orchestrator import PipelineOrchestrator
from veto_validator import VetoItemValidator

DEMO_QUESTION = ("主起升汇川变频器跳红灯报04，设备启动不了，"
                 "帮我分析原因，需要换什么备件，并安排维修人员")


class AcceptanceDemo:
    """端到端验收演示：一次运行完成流水线、双重核验与报告落盘。"""

    def __init__(self) -> None:
        """初始化四大组件。"""
        self.pipeline = PipelineOrchestrator()
        self.veto = VetoItemValidator()
        self.checker = AcceptanceChecker()
        self.reporter = IntegrationReport()

    def run(self) -> dict[str, Any]:
        """执行完整演示流程，返回汇总后的验收报告对象。"""
        result = self.pipeline.run(DEMO_QUESTION)
        veto_report = self.veto.validate(result)
        action_report = self.checker.check_actions(result)
        matrix = self.checker.check_matrix(result, veto_report)
        report = self.reporter.build(result, veto_report, action_report, matrix)
        return report

    def print_summary(self, report: dict[str, Any]) -> None:
        """在控制台打印 15 动作与 9 条否决的核验摘要。"""
        print("=== 工单03-0 ERR04 端到端综合验收（Mock环境） ===")
        print(f"总判定：{'通过' if report['overall_passed'] else '不通过'}")
        print("\n-- 15 动作 --")
        for item in report["action_report"]["items"]:
            print(f" [{item['action_id']:02d}] {item['name']}: "
                  f"{'PASS' if item['passed'] else 'FAIL'}")
        print("\n-- 9 条一票否决 --")
        for item in report["veto_report"]["items"]:
            print(f" [{item['item_id']}] {item['name']}: "
                  f"{'PASS' if item['passed'] else 'VETO'} | {item['reason']}")


def main() -> None:
    """命令行入口：运行演示并把报告写入 ../03_测试/。"""
    demo = AcceptanceDemo()
    report = demo.run()
    demo.print_summary(report)
    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "03_测试")
    json_path, md_path = demo.reporter.save(report, out_dir)
    print(f"\n报告已生成：\n  {json_path}\n  {md_path}")


if __name__ == "__main__":
    main()
