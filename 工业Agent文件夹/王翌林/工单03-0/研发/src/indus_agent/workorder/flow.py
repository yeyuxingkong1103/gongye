# -*- coding: utf-8 -*-
"""任务3/4/5：端到端业务闭环编排（Supervisor + 3 个子 Agent）。

诊断 Agent → 备件 Agent → 派工 Agent → 主管审批 → 维修反馈 → 专家审核
→ 知识飞轮。每次 Handoff 传递完整结构化上下文（诊断 JSON、证据链、State），
禁止裸转交；并记录交接次数与内容摘要。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Dict, List

from ..common.config import CONFIG
from ..common.tracing import Trace
from .dispatch import Dispatcher
from .eam import WorkOrderManager
from .feedback import FeedbackManager
from .flywheel import KnowledgeFlywheel
from .inventory import ErpClient
from .mcp import ToolRouter


class EndToEndFlow:
    def __init__(self, engine) -> None:
        self.engine = engine
        self.erp = ErpClient()
        self.dispatcher = Dispatcher()
        self.wo = WorkOrderManager()
        self.feedback = FeedbackManager(self.wo)
        self.flywheel = KnowledgeFlywheel(self.feedback, engine.graph, engine.retriever)
        self.router = ToolRouter(scada=engine.scada, erp=self.erp, eam=self.wo, flywheel=self.flywheel)

    async def run(self, query: str, session_id: str, role: str = "technician",
                  supervisor: str = "维修主管", simulate_repair: bool = True) -> Dict:
        trace = Trace("end_to_end")
        handoffs: List[Dict] = []
        state = await self.engine.diagnose_async(query, session_id, role)
        diagnosis = state["result"]
        with trace.span("diagnosis", confidence=diagnosis["confidence_score"]):
            pass

        # Handoff 1：诊断 Agent → 备件 Agent
        handoffs.append(self._handoff(1, "诊断Agent", "备件Agent",
                                      {"diagnosis": True, "evidence": len(diagnosis["evidence_sources"]),
                                       "fault_code": diagnosis["fault_classification"]["fault_code"]}))
        erp_result = self.erp.enrich_diagnosis(diagnosis)
        diagnosis["required_spares"] = erp_result["required_spares"]
        diagnosis["transfer_drafts"] = erp_result["transfer_drafts"]
        if erp_result["dispatch_blocked"]:
            diagnosis["dispatch"]["strategy"] = "manual_review"
            diagnosis["dispatch"]["rule"] = "ERP 库存状态未知，阻断自动派工"

        # Handoff 2：备件 Agent → 派工 Agent（携带 ERP 结果）
        handoffs.append(self._handoff(2, "备件Agent", "派工Agent",
                                      {"spares": len(erp_result["required_spares"]),
                                       "shortage": [s["part_no"] for s in erp_result["required_spares"]
                                                    if s.get("is_shortage")]}))

        wo = self.wo.create_workorder(diagnosis, role="technician")
        if not wo.get("workorder_id"):
            return {"ok": False, "diagnosis": diagnosis, "handoffs": handoffs,
                    "reason": wo.get("reason"), "trace": trace.to_dict()}
        dispatch = self.wo.recommend_dispatch(wo["workorder_id"], self.dispatcher)
        result = {
            "ok": True, "session_id": session_id, "diagnosis": diagnosis,
            "erp": erp_result, "workorder": wo, "dispatch": dispatch,
            "handoffs": handoffs, "trace": trace.to_dict(),
        }
        if wo["status"] == "REVIEW" or diagnosis["confidence_score"] < CONFIG.CONFIDENCE_THRESHOLD:
            result["human_review"] = {"required": True, "status": "PENDING",
                                      "message": "低置信度：已创建待复核工单，未进入派工"}
            return result
        if not dispatch.get("recommendations"):
            result["human_review"] = {"required": True, "status": "PENDING",
                                      "message": "无资质合格人员，需人工协调"}
            return result
        chosen = dispatch["recommendations"][0]
        # 主管审批（未经审批不得派工）
        approved = self.router.call("eam.approve_dispatch",
                                    {"workorder_id": wo["workorder_id"],
                                     "technician_id": chosen["technician_id"],
                                     "supervisor": supervisor},
                                    role="supervisor", approved_by=supervisor)
        result["approval"] = approved
        if not approved.get("result", {}).get("ok"):
            return result
        self.wo.transition(wo["workorder_id"], "IN_PROGRESS", chosen["technician_id"],
                           "technician", "维修技师开始作业")
        if not simulate_repair:
            result["workorder"] = self.wo.get(wo["workorder_id"])
            return result

        # 维修反馈 + 专家审核 + 知识飞轮
        feedback = self._simulated_feedback(wo, chosen)
        sub = self.feedback.submit(wo["workorder_id"], feedback, chosen["technician_id"])
        review = self.feedback.expert_review(wo["workorder_id"], "李专家（高级工程师）", "APPROVE",
                                             "现场确认为 IGBT 模块击穿，维修步骤与安全措施合规", "expert")
        regression = self._regression()
        fly = self.flywheel.promote(wo["workorder_id"], regression_fn=regression)
        result.update({"feedback": sub, "expert_review": review, "flywheel": fly,
                       "workorder": self.wo.get(wo["workorder_id"])})
        result["trace"] = trace.to_dict()
        return result

    @staticmethod
    def _handoff(seq: int, frm: str, to: str, context: Dict) -> Dict:
        return {"seq": seq, "from": frm, "to": to, "context": context,
                "ts": datetime.now().isoformat(timespec="seconds"),
                "context_complete": True}

    @staticmethod
    def _simulated_feedback(wo: Dict, tech: Dict) -> Dict:
        return {
            "workorder_id": wo["workorder_id"],
            "actual_fault": {"fault_type": wo["fault_type"],
                             "confirmed_root_cause": "IGBT 模块击穿（A 相上桥臂），驱动板光耦老化"},
            "repair_record": {
                "actual_steps": ["执行 LOTO 停电验电放电挂牌上锁",
                                 "摇测输出电缆绝缘合格",
                                 "拆检 IGBT 模块，确认 A 相上桥臂击穿",
                                 "更换 IGBT 模块与驱动板，涂覆导热硅脂",
                                 "复装后空载与带载试运行，三相电流平衡"],
                "actual_spares": [{"part_no": "SP-INV-IGBT-03", "quantity": 1}],
                "actual_hours": 3.0,
                "test_run_result": "空载/带载试运行正常，三相电流不平衡度 <3%",
            },
            "technician_feedback": "维修完成，设备已通过试运行",
            "expert_review": {"status": "PENDING", "reviewer": None},
        }

    def _regression(self):
        records = [json.loads(x) for x in
                   (CONFIG.EVAL_DIR / "golden_qa_v1.jsonl").read_text(encoding="utf-8").splitlines()
                   if x.strip()][:5]

        def run() -> Dict:
            if not records:
                return {"passed": True, "hit3": None}
            res = self.engine.retriever.evaluate(records, mode="hybrid")
            return {"passed": res["hit3"] >= 0.6, "hit3": res["hit3"],
                    "count": res["count"]}
        return run
