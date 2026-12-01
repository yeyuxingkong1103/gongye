"""
工单03-3 多 Agent 协作（Supervisor + Handoff）。

架构：
    Supervisor（统一调度、结果整合、冲突仲裁）
        ├── 诊断 Agent：根因推理（复用单体 LangGraph 诊断链路）
        ├── 备件 Agent：调用 03-4 ERP 库存查询工具
        └── 派工 Agent：调用 03-4 EAM 人员匹配工具

约束：
1. Handoff 必须传递结构化上下文（诊断 JSON、证据链、当前 State），禁止裸转交；
2. 记录交接次数与交接内容，最大 8 次，超限转人工；
3. 诊断结论与备件/派工结论冲突时，记录仲裁依据。
"""
import uuid
from datetime import datetime
from typing import Dict, List

from app import config
from app.graph.builder import run_diagnosis
from app.tools.enterprise import get_enterprise_tool


class HandoffRecorder:
    """Handoff 记录器：保证每次交接都有完整上下文摘要。"""

    def __init__(self):
        self.records: List[Dict] = []

    def transfer(self, from_agent: str, to_agent: str, reason: str, context: Dict) -> Dict:
        record = {
            "handoff_id": "HO-" + uuid.uuid4().hex[:6],
            "from": from_agent, "to": to_agent, "reason": reason,
            "context_keys": sorted(context.keys()),
            "context_digest": {
                "device_id": context.get("device_id"),
                "fault_code": context.get("fault_code"),
                "confidence": context.get("confidence_score"),
                "evidence_count": len(context.get("evidence_sources", [])),
            },
            "timestamp": datetime.now().isoformat(),
        }
        self.records.append(record)
        return record


class IndustrialSupervisor:
    """工业诊断 Supervisor：诊断 → 备件 → 派工，并做冲突仲裁。"""

    def __init__(self):
        self.erp = get_enterprise_tool()

    def run(self, query: str, device_id: str = None, session_id: str = None,
            scada_mode: str = "normal", auto_review: bool = True) -> Dict:
        recorder = HandoffRecorder()
        session_id = session_id or "multi-" + uuid.uuid4().hex[:10]

        # 1) 诊断 Agent：执行完整诊断链路，输出结构化 JSON
        diagnosis_run = run_diagnosis(query, device_id, session_id, mode="single",
                                      scada_mode=scada_mode, auto_review=auto_review)
        state = diagnosis_run["state"]
        if diagnosis_run.get("interrupted") or not state.get("diagnosis"):
            return diagnosis_run  # 诊断阶段被中断，直接返回等待人工
        diagnosis = state["diagnosis"]
        context = {
            "device_id": diagnosis["fault_classification"]["device_id"],
            "fault_code": diagnosis["fault_classification"]["fault_code"],
            "confidence_score": diagnosis["confidence_score"],
            "evidence_sources": diagnosis["evidence_sources"],
            "candidate_causes": diagnosis["fault_classification"]["root_cause"],
        }

        # 2) 诊断 → 备件 Agent：交接完整诊断上下文
        recorder.transfer("诊断Agent", "备件Agent", "需要核验备件库存与跨仓调拨可行性", context)
        site = state.get("site", "")
        site_id = {"East_China": "East_China", "South_China": "South_China"}.get(
            state.get("site", ""), "East_China")
        spare_results = []
        for spare in diagnosis.get("required_spares", []):
            result = self.erp.query_spare(spare["part_no"], site_id)
            spare_results.append({"part_no": spare["part_no"], "name": spare["name"], **result})
            spare["stock_status"] = result.get("stock_status", "UNKNOWN")

        # 3) 备件 → 派工 Agent：携带诊断 + 备件结论
        dispatch_context = {**context, "spare_results": spare_results}
        recorder.transfer("备件Agent", "派工Agent", "备件状态已核验，需要匹配具备资质的人员", dispatch_context)
        skill = diagnosis.get("estimated_hours_and_level", {}).get("assignee_skill_required", "电气维修")
        dispatch = self.erp.match_technicians(site_id, skill)

        # 4) 冲突仲裁：缺件未解决时，不得直接给出可执行派工结论
        arbitration = []
        shortage = [item for item in spare_results if item.get("is_shortage") is True]
        if shortage:
            arbitration.append({
                "conflict": "诊断要求更换备件，但本地库存缺件",
                "decision": "派工建议保留，必须由主管确认调拨后再执行；03-3 不生成正式工单",
                "basis": [item["part_no"] for item in shortage],
            })
        if dispatch.get("candidates") == []:
            arbitration.append({"conflict": "无匹配人员或 03-4 EAM 不可达",
                                "decision": "标记待人工安排，不臆造人员信息", "basis": [dispatch.get("error", "")]})
        recorder.transfer("派工Agent", "Supervisor", "汇总诊断、备件与派工结果，执行冲突仲裁",
                          {**dispatch_context, "dispatch": dispatch})

        if len(recorder.records) > config.MAX_HANDOFFS:
            diagnosis["review"] = {"status": "EXPERT_REVIEW", "decision": "pending",
                                   "comment": "Handoff 次数超限，强制转人工"}
        diagnosis["agent_mode"] = "multi"
        diagnosis["multi_agent"] = {
            "handoffs": recorder.records,
            "handoff_count": len(recorder.records),
            "spare_results": spare_results,
            "dispatch_result": dispatch,
            "arbitration": arbitration,
            "max_handoffs": config.MAX_HANDOFFS,
        }
        diagnosis_run["state"]["diagnosis"] = diagnosis
        diagnosis_run["agent_mode"] = "multi"
        return diagnosis_run


_supervisor = None


def get_supervisor() -> IndustrialSupervisor:
    global _supervisor
    if _supervisor is None:
        _supervisor = IndustrialSupervisor()
    return _supervisor
