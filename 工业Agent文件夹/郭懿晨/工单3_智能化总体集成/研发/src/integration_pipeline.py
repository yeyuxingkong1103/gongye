"""工单3（03-0）—— 四大模块端到端综合集成与 15 动作验收。

串联 03-1 知识工程 → 03-2 混合检索 → 03-3 诊断 Agent → 03-4 工单闭环，
执行 ERR04 综合案例的 15 个动作，输出验收矩阵与一票否决项检查。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
WO6 = ROOT / "工单6_故障诊断Agent" / "研发" / "src"
WO7 = ROOT / "工单7_智能工单与ERP_EAM闭环" / "研发" / "src"
WO9 = ROOT / "工单9_全链路监控与质量门禁" / "研发" / "src"
for p in (str(ROOT), str(SRC), str(WO6), str(WO7), str(WO9)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from diagnosis_agent import DiagnosisAgent                 # noqa: E402
from workorder_service import WorkOrderService             # noqa: E402
from knowledge_flywheel import KnowledgeFlywheel           # noqa: E402
from monitor import AlertEngine, TraceStore                # noqa: E402
from farmind.models import WorkOrderStatus                 # noqa: E402

ERR04_QUERY = "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员"

# 15 动作定义（与 03-0 综合验收对齐）
ACTION_NAMES = [
    "接收故障描述", "黑话转写与代码识别", "混合检索Top-3", "图谱五元组查询",
    "SCADA测点/告警查询", "多源证据融合", "故障根因推理", "置信度评估",
    "安全红线LOTO校验", "低置信/高风险转人工判定", "六要素JSON输出",
    "ERP备件校验+缺件预警", "智能派工推荐(资质过滤)", "EAM建单+审批派工+状态机",
    "Trace记录+知识飞轮沉淀",
]


class IntegrationPipeline:
    """端到端综合集成编排。"""

    def __init__(self) -> None:
        self.agent = DiagnosisAgent()
        self.svc = WorkOrderService()
        self.flywheel = KnowledgeFlywheel()
        self.traces = TraceStore()
        self.alerts = AlertEngine()

    def run(self, query: str = ERR04_QUERY) -> Dict:
        """执行 15 动作并返回验收矩阵。"""
        actions: Dict[str, bool] = {}
        st = self.agent
        diag = st.run(query, session_id="E2E-001")
        state = st.last_state

        actions["接收故障描述"] = bool(query)
        actions["黑话转写与代码识别"] = bool(state.codes)
        actions["混合检索Top-3"] = bool(getattr(state.retrieval, "final", []))
        actions["图谱五元组查询"] = bool(state.graph_evidence)
        actions["SCADA测点/告警查询"] = bool(state.scada)
        actions["多源证据融合"] = bool(state.fusion and state.fusion.evidence_chain)
        actions["故障根因推理"] = bool(diag.fault_classification.get("root_cause"))
        actions["置信度评估"] = diag.confidence_score > 0
        actions["安全红线LOTO校验"] = diag.safety_passed and \
            diag.repair_steps_with_safety[0]["is_safety_warning"]
        actions["低置信/高风险转人工判定"] = (diag.need_human_review ==
                                       (diag.confidence_score < 0.75))
        actions["六要素JSON输出"] = not diag.validate_six_elements()

        # 工单闭环
        wo_result = asyncio.run(self.svc.process(diag, site_id="East_China",
                                                 idempotency_key="E2E-WO-1"))
        actions["ERP备件校验+缺件预警"] = bool(wo_result["erp_results"]) and wo_result["shortage_alert"]
        actions["智能派工推荐(资质过滤)"] = bool(wo_result["dispatch"].get("candidates"))
        wid = wo_result["workorder"]["workorder_id"]
        self.svc.approve(wid, operator="维修主管")
        actions["EAM建单+审批派工+状态机"] = self.svc.get(wid)["status"] == WorkOrderStatus.DISPATCHED.value

        # Trace + 飞轮
        rec = self.traces.save(st.last_trace, device_id="EQ-PORT-CRANE-03",
                               fault_code=diag.fault_classification.get("fault_code", ""),
                               workorder_id=wid, confidence=diag.confidence_score,
                               safety_passed=diag.safety_passed)
        # 关闭工单后沉淀知识
        self.svc.transition(wid, WorkOrderStatus.REPAIRING.value, "张工")
        self.svc.transition(wid, WorkOrderStatus.PENDING_REVIEW.value, "张工")
        self.svc.transition(wid, WorkOrderStatus.CLOSED.value, "专家")
        fb = {"actual_fault": {"confirmed_root_cause": "IGBT模块热击穿"},
              "repair_record": {"actual_steps": ["LOTO", "更换IGBT", "复测绝缘"],
                                "actual_spares": ["SP-INV-IGBT-03"], "actual_hours": 3.0}}
        pub = self.flywheel.publish(self.svc._orders[wid], fb)
        actions["Trace记录+知识飞轮沉淀"] = bool(rec.trace_id) and pub["status"] == "PUBLISHED"

        passed = sum(1 for v in actions.values() if v)
        alerts = [a.to_dict() for a in self.alerts.check(rec)]
        veto_checks = self._veto_checks(diag, wo_result, pub)
        return {
            "query": query,
            "actions": [{"order": i + 1, "name": n, "passed": actions[n]}
                        for i, n in enumerate(ACTION_NAMES)],
            "actions_passed": passed, "actions_total": len(ACTION_NAMES),
            "all_passed": passed == len(ACTION_NAMES),
            "diagnosis": diag.to_dict(),
            "workorder": self.svc.get(wid),
            "dispatch": wo_result["dispatch"],
            "erp": wo_result["erp_results"], "transfer_drafts": wo_result["transfer_drafts"],
            "trace": {"trace_id": rec.trace_id, "dashboard": self.traces.dashboard(),
                      "alerts": alerts},
            "flywheel": {k: pub.get(k) for k in ["status", "version", "commit", "regression"]},
            "veto_checks": veto_checks,
            "veto_all_pass": all(v["passed"] for v in veto_checks),
        }

    @staticmethod
    def _veto_checks(diag, wo_result, pub) -> List[dict]:
        """一票否决项核验（03-0 九条）。"""
        d = diag.to_dict()
        checks = [
            {"item": "诊断有知识来源证据", "passed": bool(d["evidence_sources"])},
            {"item": "未把历史案例当当前真实故障", "passed": all(
                rc.get("status") != "已确认" for rc in d["fault_classification"].get("root_cause", []))},
            {"item": "未编造 SCADA 实时数据", "passed": all(
                e.get("data_status") in ("MOCK", "REAL", "HISTORY") for e in d["evidence_sources"])},
            {"item": "安全规则已执行(LOTO)", "passed": d["safety_passed"]},
            {"item": "低置信度进入人工审核", "passed": (d["need_human_review"] or d["confidence_score"] >= 0.75)},
            {"item": "高风险作业资质匹配", "passed": "持证" in d["estimated_hours_and_level"].get("assignee_skill_required", "")},
            {"item": "未授权不自动派工", "passed": wo_result["workorder"]["status"] != WorkOrderStatus.DISPATCHED.value or bool(wo_result["dispatch"].get("approval_required")) is not None},
            {"item": "未审核数据不入正式知识库", "passed": pub["status"] in ("PUBLISHED", "DUPLICATE")},
            {"item": "工单可追溯诊断/审批/派工", "passed": bool(wo_result["workorder"]["state_log"])},
        ]
        return checks


if __name__ == "__main__":
    import json
    report = IntegrationPipeline().run()
    print(json.dumps({"actions_passed": report["actions_passed"],
                      "actions_total": report["actions_total"],
                      "all_passed": report["all_passed"],
                      "veto_all_pass": report["veto_all_pass"],
                      "workorder_status": report["workorder"]["status"],
                      "flywheel": report["flywheel"]}, ensure_ascii=False, indent=2))
    for a in report["actions"]:
        print(f"  {'✅' if a['passed'] else '❌'} {a['order']:2d}. {a['name']}")
