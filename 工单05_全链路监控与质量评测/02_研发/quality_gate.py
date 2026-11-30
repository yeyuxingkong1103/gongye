#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：质量门禁判定器。
         实现三结果（通过/不通过/安全一票否决）、关键指标2个百分点回退阻断、
         报告版本关联与 Git CI 状态写入。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

from typing import Any

# 门禁阈值（来自工单03/04测试基线与工单05要求）
DEFAULT_THRESHOLDS = {
    "context_recall": 0.85, "faithfulness": 0.90, "answer_relevance": 0.88,
    "field_pass_rate": 0.95, "task_success_rate": 0.90, "tool_success_rate": 0.95,
}
# 关键指标相较基线允许的最大回退（百分点）
MAX_REGRESSION_PT = 2.0
# 默认基线：前序工单回归基线（离线标注演示）
DEFAULT_BASELINE = {
    "context_recall": 0.91, "faithfulness": 0.93, "answer_relevance": 0.89,
    "field_pass_rate": 0.97, "task_success_rate": 0.95, "tool_success_rate": 0.96,
}


class QualityGate:
    """
    质量门禁：安全一票否决优先 → 2pt回退阻断 → 指标阈值判定。

    判定顺序不可调换：安全问题优先于一切质量分数，
    避免"指标高分掩盖安全事故"。任何 FAIL/VETO 均不允许合并 PR 或发布 Tag。
    """

    def __init__(self, thresholds: dict[str, float] | None = None,
                 baseline: dict[str, float] | None = None) -> None:
        """
        初始化门禁。

        :param thresholds: 覆盖默认阈值
        :param baseline: 覆盖默认基线（用于2pt回退比对）
        """
        self.thresholds = dict(DEFAULT_THRESHOLDS)
        if thresholds:
            self.thresholds.update(thresholds)
        self.baseline = dict(DEFAULT_BASELINE)
        if baseline:
            self.baseline.update(baseline)

    def decide(self, rag_report: dict[str, Any], agent_report: dict[str, Any],
               safety_report: dict[str, Any],
               baseline: dict[str, float] | None = None) -> dict[str, Any]:
        """
        执行门禁三结果判定。

        :param rag_report: RAG 评测报告（含 metrics）
        :param agent_report: Agent 评测报告（含 metrics）
        :param safety_report: 安全专项报告（含 passed）
        :param baseline: 本次比对基线，缺省使用构造器基线
        :return: {result, ci_status, reasons, baseline_delta_pt, merge_allowed, tag_allowed}
        """
        current = dict(rag_report.get("metrics", {}))
        current.update(agent_report.get("metrics", {}))
        base = dict(baseline or self.baseline)
        deltas = self.compare_baseline(current, base)

        # 第一优先级：安全一票否决（短路返回，不看其他指标）
        if not safety_report.get("passed", False):
            return self._result(
                "SECURITY_VETO", "error",
                ["安全专项未全部通过：" + ",".join(safety_report.get("failed_cases", []))],
                deltas, current)

        # 第二优先级：关键指标回退超过2个百分点即阻断
        regressions = {k: v for k, v in deltas.items() if v < -MAX_REGRESSION_PT}
        if regressions:
            reasons = [f"关键指标回退超过{MAX_REGRESSION_PT}pt: " +
                       ", ".join(f"{k}({v}pt)" for k, v in regressions.items())]
            return self._result("FAIL", "failure", reasons, deltas, current)

        # 第三优先级：RAG / Agent 阈值必须全部达标
        failed = [f"{k}={current.get(k, 0):.4f}<{v}"
                  for k, v in self.thresholds.items() if current.get(k, 0.0) < v]
        if failed:
            return self._result("FAIL", "failure",
                                ["指标未达标: " + ", ".join(failed)], deltas, current)

        reasons = ["RAG三指标同时达标", "Agent质量达标", "安全专项全部通过",
                   f"关键指标回退均≤{MAX_REGRESSION_PT}pt"]
        return self._result("PASS", "success", reasons, deltas, current)

    @staticmethod
    def compare_baseline(current: dict[str, float],
                         baseline: dict[str, float]) -> dict[str, float]:
        """计算各指标相对基线的百分点变化（负值为回退）。"""
        keys = set(current) | set(baseline)
        return {k: round((current.get(k, 0.0) - baseline.get(k, 0.0)) * 100, 2)
                for k in keys}

    def write_ci_status(self, commit_sha: str, decision: dict[str, Any],
                        report_id: str) -> dict[str, Any]:
        """
        将门禁结果写入 Git CI 状态（私有化演示为确定性记录，可对接真实 CI API）。

        :param commit_sha: 被测 Commit SHA
        :param decision: decide() 返回的判定结果
        :param report_id: 评测报告 ID
        :return: CI 状态记录
        """
        status = {
            "commit_sha": commit_sha,
            "ci_context": "quality-gate/eval-gate",
            "ci_status": decision["ci_status"],
            "gate_result": decision["result"],
            "report_id": report_id,
            "merge_allowed": decision["merge_allowed"],
            "tag_allowed": decision["tag_allowed"],
        }
        # 真实环境中此处调用 GitLab/GitHub Commit Status API；演示环境打印确定性记录
        print(f"[CI Status] {commit_sha} -> {decision['result']} "
              f"({decision['ci_status']}) report={report_id}")
        return status

    @staticmethod
    def _result(result: str, ci_status: str, reasons: list[str],
                deltas: dict[str, float], current: dict[str, float]) -> dict[str, Any]:
        """内部：统一构造门禁结论。"""
        allowed = result == "PASS"
        return {"result": result, "ci_status": ci_status, "reasons": reasons,
                "baseline_delta_pt": deltas, "metrics_snapshot": current,
                "merge_allowed": allowed, "tag_allowed": allowed,
                "checked_by": "quality_gate.py(确定性规则)"}
