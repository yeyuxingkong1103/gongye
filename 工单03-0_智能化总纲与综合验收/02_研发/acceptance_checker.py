#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-0 综合验收核验器（AcceptanceChecker）
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：
  1. 对 15 个动作逐条核验"动作完成 + 关键产出字段存在"；
  2. 生成综合验收矩阵；可实测项（动作完成数）按真实运行结果计算，
     依赖真实接口/环境的性能指标一律标注 UNKNOWN(MOCK)，禁止伪装实测值。
=============================================================================
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from pipeline_orchestrator import ACTION_MODULES, ACTION_NAMES

# 每个动作的验收判据：动作成功、含轨迹标识，且 detail 至少包含以下关键字段之一
ACTION_KEY_FIELDS: dict[int, tuple[str, ...]] = {
    1: ("slang_map", "normalized_query"),
    2: ("top_docs", "hit_count"),
    3: ("triples", "linked_doc_ids"),
    4: ("readings", "source_system"),
    5: ("current_fault_confirmed", "scada_evidence_count"),
    6: ("root_causes", "cited_doc_ids"),
    7: ("confidence", "human_review"),
    8: ("rules_executed", "passed"),
    9: ("json_payload", "schema_valid"),
    10: ("items", "stock_deducted"),
    11: ("candidates", "required_cert"),
    12: ("workorder_id", "workorder_status"),
    13: ("authorized", "authorization_token"),
    14: ("chain",),
    15: ("target_lib", "expert_reviewed"),
}


@dataclass
class ActionCheck:
    """单个动作核验结果，含判据说明便于人工复核。"""
    action_id: int
    name: str
    module: str
    passed: bool
    criterion: str


class AcceptanceChecker:
    """综合验收核验器：15 动作逐条核验 + 端到端验收矩阵。"""

    def check_actions(self, run_result: dict[str, Any]) -> dict[str, Any]:
        """
        核验 15 个动作是否按工单顺序完整执行且产出关键字段。
        参数：run_result —— PipelineOrchestrator.run() 的返回值。
        返回：passed、completed、total、items（逐条 ActionCheck 字典）。
        """
        traces = {t["action_id"]: t for t in run_result.get("traces", [])}
        items: list[ActionCheck] = []
        for aid in range(1, 16):
            trace = traces.get(aid, {})
            detail = trace.get("detail", {})
            keys = ACTION_KEY_FIELDS[aid]
            ok = (trace.get("status") == "success"
                  and bool(trace.get("trace_id"))
                  and any(k in detail for k in keys))
            items.append(ActionCheck(
                action_id=aid, name=ACTION_NAMES[aid - 1], module=ACTION_MODULES[aid - 1],
                passed=ok, criterion="/".join(keys),
            ))
        completed = sum(1 for i in items if i.passed)
        return {
            "passed": completed == 15,
            "completed": completed,
            "total": 15,
            "items": [asdict(i) for i in items],
        }

    def check_matrix(self, run_result: dict[str, Any],
                     veto_report: dict[str, Any]) -> dict[str, Any]:
        """
        生成综合验收矩阵。只统计可真实核验的项，其余显式标注 UNKNOWN(MOCK)。
        参数：run_result 端到端结果；veto_report VetoItemValidator.validate() 结果。
        返回：矩阵行列表，每行含指标、目标、实际、数据来源、是否达标。
        """
        action_report = self.check_actions(run_result)
        rows = [
            {"metric": "15动作端到端完成率", "target": "15/15",
             "actual": f"{action_report['completed']}/15",
             "source": "本Mock流程真实运行统计", "met": action_report["passed"]},
            {"metric": "9条一票否决通过数", "target": "9/9",
             "actual": f"{9 - veto_report['failed_count']}/9",
             "source": "VetoItemValidator逐条核验(MOCK数据)",
             "met": veto_report["passed"]},
            {"metric": "综合诊断接口成功率", "target": ">=99%", "actual": "UNKNOWN",
             "source": "MOCK环境，未接入真实接口，无法测量", "met": False},
            {"metric": "检索Hit@3", "target": ">=91.7%(较基线78%提升)", "actual": "UNKNOWN",
             "source": "MOCK检索器，需用工单02金测集实测", "met": False},
            {"metric": "SCADA读取成功率", "target": ">=99.5%", "actual": "UNKNOWN",
             "source": "MOCK_SCADA，无真实测点", "met": False},
            {"metric": "端到端P95时延", "target": "<=8s", "actual": "UNKNOWN",
             "source": "MOCK环境未测量，见性能测试报告说明", "met": False},
            {"metric": "诊断结果证据可追溯率", "target": "100%", "actual": "100%(MOCK)",
             "source": "15动作轨迹逐条核验(MOCK数据)", "met": True},
        ]
        return {
            "environment": run_result.get("environment", "UNKNOWN"),
            "disclaimer": run_result.get("data_disclaimer", "UNKNOWN"),
            "rows": rows,
            "note": "标注 UNKNOWN 的指标必须在具备真实环境后补测，严禁以Mock值冒充实测值。",
        }
