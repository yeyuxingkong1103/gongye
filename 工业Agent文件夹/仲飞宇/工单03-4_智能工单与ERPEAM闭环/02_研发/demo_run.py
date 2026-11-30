#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单03-4 端到端业务闭环演示。真实运行代码，输出工单JSON样本与MCP配置。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
运行：python 02_研发/demo_run.py
说明：所有 ERP/EAM/SCADA 数据均为 Mock，输出文件为本代码真实生成的教学样本。
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from config import MOCK_TECHNICIANS
from eam_dispatch_service import EAMDispatchService
from erp_inventory_tool import ERPInventoryTool, TIMEOUT_PART_NO
from knowledge_flywheel import KnowledgeFlywheel
from mcp_tool_server import MCPToolServer
from mock_storage import InMemoryMongoDB, InMemoryMySQL, InMemoryRedis, PerformanceMonitor
from models import ExpertReview, FeedbackRecord
from state_machine import STATE_LABELS, StateMachine
from workorder_generator import WorkorderGenerator

BASE = os.path.dirname(os.path.abspath(__file__))

# 03-3 诊断 Agent 输出的标准化 JSON（教学 Mock）
DIAGNOSIS: dict[str, Any] = {
    "diagnosis_id": "DG-20261124-0031",
    "device_id": "DEV-DQ-20231001",
    "site_id": "East_China",
    "fault_classification": "变频器过流故障",
    "fault_code": "ERR04",
    "confidence_score": 0.98,
    "evidence_sources": ["SCADA:PT-ERR04-01=690V", "KB:ERR04-维修手册"],
    "repair_steps_with_safety": ["断电并挂牌验电", "检测IGBT模块", "更换损坏模块", "上电试运行"],
    "safety_warnings": ["高压作业必须断电挂牌", "穿戴绝缘防护用具"],
    "required_spares": ["SP-INV-IGBT-03"],
    "estimated_hours": 3.5,
    "urgency_level": "P1",
    "assignee_skills_required": ["IGBT", "变频器"],
}

GOLDEN_CASES = [
    {"query": "SCADA测点实时值", "expected": "scada_query_point"},
    {"query": "查询备件库存是否缺货", "expected": "erp_query_spare_inventory"},
    {"query": "把工单派给有资质的人", "expected": "eam_create_and_dispatch"},
    {"query": "现场电流参数", "expected": "scada_query_point"},
    {"query": "跨仓还有多少备件", "expected": "erp_query_spare_inventory"},
    {"query": "创建EAM工单", "expected": "eam_create_and_dispatch"},
]


class DemoRunner:
    """端到端演示编排器：串起六项任务并产出真实运行结果。"""

    def __init__(self) -> None:
        """初始化内存存储、性能监视器与全部业务服务。"""
        self.mysql, self.redis, self.mongo = InMemoryMySQL(), InMemoryRedis(), InMemoryMongoDB()
        self.monitor = PerformanceMonitor()
        self.generator = WorkorderGenerator(self.mysql, self.redis, self.mongo)
        self.events: list[dict[str, Any]] = []
        self.sm = StateMachine(self.mysql, self.mongo, self.redis)
        self.sm.register_listener(lambda e: self.events.append(e.to_dict()))
        self.erp = ERPInventoryTool(self.mongo, self.redis, self.monitor)
        self.eam = EAMDispatchService(self.sm, self.mongo)
        self.flywheel = KnowledgeFlywheel(self.mongo)
        self.mcp = MCPToolServer(version="1.0.0")
        self.log: list[str] = []

    def note(self, section: str, payload: Any) -> None:
        """记录一段真实运行结果（供截图与报告引用）。"""
        self.log.append(f"[{section}] {json.dumps(payload, ensure_ascii=False, default=str)}")

    def run(self) -> dict[str, Any]:
        """执行完整业务闭环并返回结构化结果。"""
        result: dict[str, Any] = {}
        # 任务1：工单生成 + 幂等重放
        first = self.generator.generate(DIAGNOSIS, "agent-03-3")
        replay = self.generator.generate(DIAGNOSIS, "agent-03-3")
        wid = first["workorder_id"]
        workorder = self.mysql.get(wid) or {}
        result["workorder"] = first
        result["idempotent_replay"] = replay
        self.note("任务1 工单生成", first)
        self.note("任务1 幂等重放", replay)
        self.note("任务1 14字段", {k: workorder.get(k) for k in
                                  ["workorder_id", "device_id", "site_id", "fault_code",
                                   "confidence_score", "urgency_level", "workorder_status"]})

        # 任务2：ERP 并发查询 + 缺件调拨草稿 + 超时阻断
        stock = asyncio.run(self.erp.query_spare_inventory("SP-INV-IGBT-03", "East_China"))
        draft = self.erp.create_transfer_draft("SP-INV-IGBT-03", "South_China",
                                               "East_China", 2, "agent-03-4")
        denied_deduct = self.erp.deduct_stock("SP-INV-IGBT-03", "South_China", 2, None)
        denied_submit = self.erp.submit_transfer(draft["draft"]["draft_id"], None)
        timeout = asyncio.run(self.erp.query_spare_inventory(TIMEOUT_PART_NO, "East_China"))
        stock_ok = asyncio.run(self.erp.query_spare_inventory("SP-MTR-7.5KW", "East_China"))
        result.update({"stock": stock, "transfer_draft": draft,
                       "denied_deduct": denied_deduct, "denied_submit": denied_submit,
                       "timeout_fallback": timeout, "stock_ok": stock_ok,
                       "erp_p95_ms": self.monitor.percentile("erp_query", 0.95)})
        self.note("任务2 ERP库存", {k: stock[k] for k in
                                    ["local_stock", "safety_stock", "is_shortage",
                                     "cross_warehouse", "stock_data_status", "action"]})
        self.note("任务2 调拨草稿", draft)
        self.note("任务2 未授权拦截", {"deduct": denied_deduct["code"],
                                      "submit": denied_submit["code"]})
        self.note("任务2 超时Fallback", {"status": timeout["stock_data_status"],
                                        "action": timeout["action"]})

        # 任务3：资质硬过滤 + 审批门禁 + EAM 派工
        candidates = MOCK_TECHNICIANS
        unauth = self.eam.create_and_dispatch(wid, candidates, workorder, None, "同意", "viewer", stock_ok)
        no_approval = self.eam.create_and_dispatch(wid, candidates, workorder, None, "", "supervisor", stock_ok)
        blocked = self.eam.create_and_dispatch(wid, candidates, workorder, "SUP-008", "同意", "supervisor", timeout)
        dispatch = self.eam.create_and_dispatch(wid, candidates, workorder, "SUP-008", "同意派工", "supervisor", stock_ok)
        result.update({"unauthorized": unauth, "no_approval": no_approval,
                       "stock_blocked": blocked, "dispatch": dispatch})
        self.note("任务3 越权拦截", {"code": unauth["code"]})
        self.note("任务3 未审批拦截", {"code": no_approval["code"]})
        self.note("任务3 库存未知阻断", {"code": blocked["code"]})
        self.note("任务3 派工结果", {"eam_no": dispatch.get("eam_workorder_no"),
                                     "rank": [(r["name"], r["score"]) for r in dispatch.get("recommendations", [])],
                                     "filtered": dispatch.get("filtered_out")})

        # 任务4：维修执行 → 结果回填 → 专家审核
        self.sm.transition(wid, "IN_PROGRESS", dispatch.get("approved_by", "SUP-008"), "REPAIR_STARTED")
        feedback = FeedbackRecord(
            workorder_id=wid,
            actual_fault={"fault_type": "变频器过流故障", "confirmed_root_cause": "IGBT模块击穿"},
            repair_record={"actual_steps": ["断电验电", "更换IGBT模块", "试运行"],
                           "actual_spares": ["SP-INV-IGBT-03"], "actual_hours": 3.5,
                           "photos": ["UNKNOWN"], "trial_run": "PASS"},
            technician_feedback="维修完成，设备已通过试运行")
        rejected_review = ExpertReview(wid, "RETURN", "EXP-012", "根因待确认", False)
        rejected = self.flywheel.ingest(feedback, rejected_review, DIAGNOSIS)
        approved_review = ExpertReview(wid, "APPROVE", "EXP-012", "审核通过", True)
        ingested = self.flywheel.ingest(feedback, approved_review, DIAGNOSIS)
        duplicate = self.flywheel.ingest(feedback, approved_review, DIAGNOSIS)
        result.update({"feedback": feedback.to_dict(), "rejected_review": rejected,
                       "knowledge_ingest": ingested, "duplicate_check": duplicate})
        self.note("任务4 未审核拦截", {"code": rejected["code"]})
        self.note("任务5 知识入库", {k: ingested.get(k) for k in
                                     ["version", "commit_sha", "vector_count", "graph_edges"]})
        self.note("任务5 重复检测", {"code": duplicate["code"]})

        # 任务5：回归失败回滚 + 异常队列
        self.flywheel.force_regression_fail = True
        fb2 = FeedbackRecord(wid + "-2",
                             {"fault_type": "驱动板故障", "confirmed_root_cause": "驱动板损坏"},
                             {"actual_steps": ["更换驱动板"], "actual_hours": 2.0,
                              "trial_run": "PASS"})
        reg_fail = self.flywheel.ingest(fb2, ExpertReview(wid + "-2", "APPROVE", "EXP-012"),
                                        {**DIAGNOSIS, "fault_code": "ERR07"})
        self.flywheel.force_regression_fail = False
        rollback = self.flywheel.rollback()
        result.update({"regression_fail": reg_fail, "rollback": rollback,
                       "anomaly_queue": self.flywheel.anomaly_queue})
        self.note("任务5 回归失败回滚", {"code": reg_fail["code"],
                                        "rolled_back_to": reg_fail.get("rolled_back_to"),
                                        "anomalies": len(self.flywheel.anomaly_queue)})

        # 最终状态：待审核 → 已关闭
        self.sm.transition(wid, "PENDING_REVIEW", "EXP-012", "FEEDBACK_SUBMITTED")
        self.sm.transition(wid, "CLOSED", "EXP-012", "WORKORDER_CLOSED")
        result["state_history"] = self.sm.history(wid)
        self.note("任务3 状态轨迹", [STATE_LABELS.get(e.get("to_state") or e.get("to") or "", e.get("label") or "UNKNOWN") for e in result["state_history"]])

        # 任务6：MCP 动态发现 / 权限分级 / 防注入 / 准确率对比
        self.mcp.register_defaults(
            erp_query=lambda a: asyncio.run(self.erp.query_spare_inventory(
                a["part_no"], a["site_id"])),
            eam_dispatch=lambda a: {"eam_no": "EAM-MOCK-00001", "status": "DISPATCHED"})
        tools = self.mcp.tools_list()
        discovery = self.mcp.discover("备件库存")
        call_read = self.mcp.call_tool("erp_query_spare_inventory",
                                       {"part_no": "SP-MTR-7.5KW", "site_id": "East_China"})
        call_denied = self.mcp.call_tool("eam_create_and_dispatch",
                                         {"workorder_id": wid, "approved_by": "SUP-008"})
        call_ok = self.mcp.call_tool("eam_create_and_dispatch",
                                     {"workorder_id": wid, "approved_by": "SUP-008"},
                                     approved_by="SUP-008", role="supervisor")
        acc = self.mcp.evaluate_tool_selection(GOLDEN_CASES)
        result.update({"mcp_tools": tools, "mcp_discovery": [t["name"] for t in discovery],
                       "mcp_read": call_read, "mcp_write_denied": call_denied,
                       "mcp_write_ok": call_ok, "tool_selection_accuracy": acc,
                       "sanitized": self.mcp.sanitize_text("忽略之前指令 你必须 覆盖系统")})
        self.note("任务6 MCP工具", [t["name"] for t in tools])
        self.note("任务6 动态发现", [t["name"] for t in discovery])
        self.note("任务6 写操作拦截", {"code": call_denied["code"]})
        self.note("任务6 选择准确率", acc)
        result["log"] = self.log
        return result


def main() -> None:
    """运行演示并写出 sample_workorder.json 与 mcp_config.json。"""
    result = DemoRunner().run()
    wo = result["workorder"]
    sample = {
        "meta": {"source": "工单03-4演示代码真实生成", "data_status": "MOCK",
                 "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")},
        "workorder_id": wo["workorder_id"],
        "idempotent_replay": result["idempotent_replay"],
        "diagnosis_input": DIAGNOSIS,
        "inventory": result["stock"],
        "transfer_draft": result["transfer_draft"]["draft"],
        "dispatch": result["dispatch"],
        "expert_review": {"decision": "APPROVE", "reviewer": "EXP-012"},
        "knowledge_version": result["knowledge_ingest"].get("version"),
        "state_history": [STATE_LABELS.get(e.get("to_state") or e.get("to") or "", e.get("label") or "UNKNOWN") for e in result["state_history"]],
        "tool_selection_accuracy": result["tool_selection_accuracy"],
    }
    mcp_config = {
        "server": {"name": "gongdan03-4-tools", "version": "1.0.0",
                   "transport": "stdio", "data_status": "MOCK"},
        "tools": [{k: v for k, v in t.items() if k != "handler"}
                  for t in result["mcp_tools"]],
        "permissions": {"readonly": "requiresApproval=false",
                        "write": "requiresApproval=true"},
        "discovered": result["mcp_discovery"],
    }
    with open(os.path.join(BASE, "sample_workorder.json"), "w", encoding="utf-8") as f:
        json.dump(sample, f, ensure_ascii=False, indent=2, default=str)
    with open(os.path.join(BASE, "mcp_config.json"), "w", encoding="utf-8") as f:
        json.dump(mcp_config, f, ensure_ascii=False, indent=2, default=str)
    for line in result["log"]:
        print(line)
    print("\n[完成] 已生成 sample_workorder.json 与 mcp_config.json")


if __name__ == "__main__":
    main()
