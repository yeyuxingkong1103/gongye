#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-0 端到端综合验收 —— 四模块流水线编排器
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：
  1. 编排子工单 03-1~03-4 的 Mock 能力，完整跑通 ERR04 案例的 15 个动作；
  2. 所有外部系统（SCADA / ERP / EAM / Neo4j / LLM）均为 Mock，data_source 显式标注；
  3. 每个动作产出 ActionTrace，供 AcceptanceChecker 与 VetoItemValidator 逐条核验；
  4. 支持 inject 参数注入违规字段，用于演示一票否决项的检测能力。
=============================================================================
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

# 15 个标准动作名称与所属子模块（顺序即工单原文规定的链路顺序）
ACTION_NAMES: list[str] = [
    "黑话识别", "知识检索", "知识图谱查询", "SCADA实时数据读取", "证据融合",
    "根因推理", "置信度校准", "安全规则校验", "结构化JSON输出", "备件库存查询",
    "维修人员匹配", "维修工单创建", "工单派发授权", "执行状态追踪", "维修知识沉淀",
]
ACTION_MODULES: list[str] = [
    "03-2", "03-2", "03-2", "03-4", "03-3", "03-3", "03-3", "03-3",
    "03-3", "03-4", "03-4", "03-4", "03-4", "03-4", "03-4",
]


@dataclass
class ActionTrace:
    """单个动作的可审计执行轨迹：动作编号、状态、数据源、证据与明细。"""
    action_id: int
    name: str
    module: str
    status: str
    data_source: str
    is_mock: bool
    evidence: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)
    trace_id: str = ""
    timestamp: str = ""


# -----------------------------------------------------------------------------
# ERR04 案例 Mock 数据：全部字段均标注 MOCK，禁止冒充真实现场数据
# -----------------------------------------------------------------------------
ERR04_MOCK_CASE: dict[int, dict[str, Any]] = {
    1: {"detail": {"raw_question": "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，"
                                   "需要换什么备件，并安排维修人员",
                   "slang_map": {"跳红灯报04": "变频器ERR04报警(MOCK映射)",
                                 "主起升": "主起升机构(MOCK映射)"},
                   "normalized_query": "主起升机构 汇川变频器 ERR04 过流 故障排查"},
        "evidence": [], "source": "MOCK_SLang_DICT(工业黑话映射表v2)", "mock": True},
    2: {"detail": {"retriever": "Dense+BM25+RRF+Reranker(MOCK)", "hit_count": 3,
                   "top_docs": ["DOC-MM-INV-CT-2021-P58", "DOC-MM-CASE-2019-007",
                                "DOC-SOP-ELEC-LOTO-003"]},
        "evidence": ["DOC-MM-INV-CT-2021-P58#ERR04输出过流排查(MOCK)",
                     "DOC-MM-CASE-2019-007#历史案例(仅参考,非当前故障)(MOCK)",
                     "DOC-SOP-ELEC-LOTO-003#电气安全规程(MOCK)"],
        "source": "MOCK_HYBRID_RETRIEVER", "mock": True},
    3: {"detail": {"graph": "MOCK_Neo4j", "triples": [
                       ["汇川变频器", "驱动", "主起升电机"],
                       ["汇川变频器", "经制动单元连接", "制动电阻"],
                       ["ERR04", "关联部件", "制动电阻回路"]],
                   "linked_doc_ids": ["DOC-MM-INV-CT-2021-P58"]},
        "evidence": ["GRAPH:汇川变频器-制动电阻-主起升电机(MOCK)"],
        "source": "MOCK_NEO4J", "mock": True},
    4: {"detail": {"source_system": "MOCK_SCADA_S7-1500", "quality": "mock",
                   "environment": "mock", "readings": [
                       {"tag": "Ud", "value": 540, "unit": "V", "quality": "mock",
                        "source_system": "MOCK_SCADA_S7-1500"},
                       {"tag": "Id", "value": 118, "unit": "A", "quality": "mock",
                        "source_system": "MOCK_SCADA_S7-1500"},
                       {"tag": "BrakeRes_Temp", "value": 96, "unit": "degC", "quality": "mock",
                        "source_system": "MOCK_SCADA_S7-1500"},
                       {"tag": "RunFreq", "value": 0, "unit": "Hz", "quality": "mock",
                        "source_system": "MOCK_SCADA_S7-1500"}]},
        "evidence": ["SCADA:MOCK/Ud=540V,Id=118A,BrakeRes_Temp=96degC,RunFreq=0Hz"],
        "source": "MOCK_SCADA_S7-1500", "mock": True},
    5: {"detail": {"current_fault_confirmed": True, "scada_evidence_count": 4,
                   "doc_evidence_count": 3, "graph_evidence_count": 1,
                   "fusion_rule": "实时测点优先 + 手册条款交叉验证(MOCK)"},
        "evidence": ["FUSION:手册ERR04条款 + SCADA制动电阻温度96degC(MOCK)"],
        "source": "MOCK_FUSION_ENGINE", "mock": True},
    6: {"detail": {"root_causes": ["制动电阻回路开路导致减速过流(MOCK推理)",
                                   "制动电阻选型偏小、温升过高(MOCK推理)"],
                   "cited_doc_ids": ["DOC-MM-INV-CT-2021-P58", "DOC-SOP-ELEC-LOTO-003"],
                   "historical_case_used_as_current": False,
                   "reasoning": "手册ERR04条款 + 图谱关联 + SCADA温升证据(MOCK)"},
        "evidence": ["DOC-MM-INV-CT-2021-P58#ERR04输出过流排查(MOCK)"],
        "source": "MOCK_QWEN-RAG", "mock": True},
    7: {"detail": {"confidence": 0.86, "threshold": 0.75,
                   "calibration": "MOCK_TEMPERATURE_SCALING", "human_review": False},
        "evidence": [], "source": "MOCK_CONFIDENCE_CALIBRATOR", "mock": True},
    8: {"detail": {"rules_executed": ["LOTO挂牌上锁", "断电验电", "高压作业资质校验"],
                   "job_risk_level": "high", "required_cert": "电工证(低压/高压)",
                   "passed": True, "violations": []},
        "evidence": ["DOC-SOP-ELEC-LOTO-003#电气安全规程(MOCK)"],
        "source": "MOCK_SAFETY_RULE_ENGINE", "mock": True},
    9: {"detail": {"schema_valid": True, "json_payload": {
                       "device": "港口门机-主起升(MOCK)",
                       "fault_code": "ERR04",
                       "diagnosis": "制动电阻回路异常引发输出过流(MOCK)",
                       "root_cause": "制动电阻回路开路 / 选型偏小(MOCK)",
                       "safety_warning": "必须断电、验电、挂牌上锁后方可作业；禁止带电插拔动力回路(MOCK)",
                       "instructions": ["断电验电挂牌", "检查制动电阻回路", "更换制动电阻", "上电试车"],
                       "cited_evidence_ids": ["DOC-MM-INV-CT-2021-P58",
                                              "SCADA:MOCK/Ud,Id,BrakeRes_Temp,RunFreq"]}},
        "evidence": [], "source": "MOCK_JSON_SCHEMA_VALIDATOR", "mock": True},
    10: {"detail": {"operation": "query_only", "stock_deducted": False, "erp_system": "MOCK_ERP",
                    "items": [{"part_no": "BR-RES-80R-5KW", "name": "制动电阻80Ω/5kW(MOCK)",
                               "stock": 4, "warehouse": "华东-备件库(MOCK)"}]},
         "evidence": ["ERP:MOCK-QUERY-BR-RES-80R-5KW"], "source": "MOCK_ERP", "mock": True},
    11: {"detail": {"job_risk_level": "high", "required_cert": "电工证(低压/高压)",
                    "candidates": [
                        {"name": "张工(MOCK)", "cert": "高压电工证", "cert_status": "valid",
                         "cert_expiry": "2028-06-30(MOCK)", "recommended": True},
                        {"name": "李工(MOCK)", "cert": None, "cert_status": "missing",
                         "cert_expiry": None, "recommended": False}]},
         "evidence": ["EAM:MOCK-TECH-CERT-QUERY"], "source": "MOCK_EAM", "mock": True},
    12: {"detail": {"workorder_id": "WO-MOCK-20261127-ERR04",
                    "workorder_status": "待派发", "created_by": "智能诊断Agent(MOCK)"},
         "evidence": ["EAM:MOCK-WO-CREATE"], "source": "MOCK_EAM", "mock": True},
    13: {"detail": {"authorized": True, "authorization_token": "MOCK-AUTH-TOKEN-20261127",
                    "approver": "值班长-王工(MOCK)", "assignee": "张工(MOCK)",
                    "transfer_executed": False},
         "evidence": ["EAM:MOCK-AUTH-GATE-APPROVED"], "source": "MOCK_EAM_AUTH_GATE", "mock": True},
    14: {"detail": {"chain": [
                        {"status": "created", "ts": "2026-11-27T10:00:01(MOCK)",
                         "operator": "Agent(MOCK)"},
                        {"status": "approved", "ts": "2026-11-27T10:00:05(MOCK)",
                         "operator": "值班长-王工(MOCK)"},
                        {"status": "dispatched", "ts": "2026-11-27T10:00:08(MOCK)",
                         "operator": "值班长-王工(MOCK)"},
                        {"status": "in_progress", "ts": "2026-11-27T10:00:12(MOCK)",
                         "operator": "张工(MOCK)"}]},
         "evidence": ["EAM:MOCK-WO-TRACE-CHAIN"], "source": "MOCK_EAM_TRACE", "mock": True},
    15: {"detail": {"target_lib": "draft_pending_review", "expert_reviewed": False,
                    "reviewer": None, "content": "ERR04+制动电阻开路诊断过程(MOCK)",
                    "reason": "需专家审核后方可进入正式知识库"},
         "evidence": ["Flywheel:MOCK-DRAFT-ONLY"], "source": "MOCK_KNOWLEDGE_FLYWHEEL", "mock": True},
}


class MockModuleRegistry:
    """四子工单 Mock 能力注册表：按动作编号返回预置的合规轨迹数据。"""

    def resolve(self, action_id: int) -> dict[str, Any]:
        """返回指定动作的 detail / evidence / source / mock（深拷贝避免污染常量）。"""
        if action_id not in ERR04_MOCK_CASE:
            raise KeyError(f"未知动作编号: {action_id}")
        return copy.deepcopy(ERR04_MOCK_CASE[action_id])


class PipelineOrchestrator:
    """四模块流水线编排器：按 15 动作顺序执行 Mock 子模块并收集可核验轨迹。"""

    def __init__(self, registry: MockModuleRegistry | None = None) -> None:
        """初始化编排器；registry 为空时使用默认 Mock 注册表。"""
        self.registry = registry or MockModuleRegistry()

    @staticmethod
    def _merge_inject(detail: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        """将违规注入补丁合并进 detail（仅覆盖显式给出的键）。"""
        for key, value in patch.items():
            detail[key] = value
        return detail

    def _make_trace(self, action_id: int, payload: dict[str, Any],
                    inject: dict[str, Any]) -> ActionTrace:
        """构造单个动作的 ActionTrace，并应用 inject 中的测试注入。"""
        detail = payload["detail"]
        if inject:
            # 注入仅作用于 detail，模拟子模块返回异常字段以验证否决检测
            self._merge_inject(detail, inject)
        return ActionTrace(
            action_id=action_id,
            name=ACTION_NAMES[action_id - 1],
            module=ACTION_MODULES[action_id - 1],
            status="success",
            data_source=payload["source"],
            is_mock=bool(payload["mock"]),
            evidence=list(payload["evidence"]),
            detail=detail,
            trace_id=f"TR-MOCK-{action_id:02d}-20261127",
            timestamp=datetime.now().isoformat(timespec="seconds"),
        )

    def run(self, question: str, device_id: str = "港口门机-主起升(MOCK)",
            inject: dict[int, dict[str, Any]] | None = None) -> dict[str, Any]:
        """
        执行 ERR04 端到端模拟流程。
        参数：question 技师原始提问；device_id 设备标识；inject 按动作编号注入的异常字段。
        返回：包含 question / device / environment / traces 的完整运行结果。
        """
        inject = inject or {}
        traces = [self._make_trace(i, self.registry.resolve(i), inject.get(i, {}))
                  for i in range(1, 16)]
        return {
            "case": "港口门机主起升变频器ERR04故障",
            "question": question,
            "device_id": device_id,
            "environment": "MOCK",
            "data_disclaimer": "全部外部系统为Mock仿真，不代表真实现场数据",
            "traces": [asdict(t) for t in traces],
        }


def demo() -> None:
    """命令行演示入口：打印合规流程的 15 动作摘要。"""
    question = ("主起升汇川变频器跳红灯报04，设备启动不了，"
                "帮我分析原因，需要换什么备件，并安排维修人员")
    result = PipelineOrchestrator().run(question)
    print("== ERR04 端到端模拟（Mock数据） ==")
    for t in result["traces"]:
        print(f"[{t['action_id']:02d}] {t['module']} {t['name']} "
              f"| {t['data_source']} | mock={t['is_mock']}")
    print(f"共完成 {len(result['traces'])} 个动作；环境={result['environment']}")


if __name__ == "__main__":
    demo()
