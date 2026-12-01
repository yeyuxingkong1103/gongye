"""
工单03-3 LangGraph 节点（三）：安全红线校验、人工审核与结构化输出。

关键设计：
- 安全校验必须在输出前执行，LOTO 不完整时自动补齐首步；
- 低置信度（<0.75）或高风险作业必须进入人工审核节点（LangGraph interrupt）；
- 输出前用 Pydantic 校验 JSON Schema，并再次执行安全红线校验；
- 只有审核通过且未被安全拦截的结论才写入长期记忆。
"""
from datetime import datetime

from langgraph.types import interrupt

from app.graph.nodes_reason import _bump
from app.models import (DiagnosisOutput, EvidenceItem, FaultClassification,
                        HoursAndLevel, RepairStep, RequiredSpare, RootCause)
from app.services.cache import count_tokens, get_governor
from app.services.memory import get_memory
from app.services.safety import get_safety_guard
from app.services.tracing import node_span
from app.tools.kg import get_kg


# ---------------- 4. 安全校验 ----------------
def safety_node(state: dict) -> dict:
    """安全红线校验：LOTO 完整性、违规表述、输出前二次校验。"""
    with node_span(state["trace_id"], "safety_check") as span:
        result = get_safety_guard().validate_steps(
            state.get("draft_steps", []), state.get("raw_query", ""))
        status = "BLOCKED" if result["blocked"] else "RUNNING"
        span["evidence_digest"] = f"passed={result['passed']}, violations={len(result['violations'])}"
        return _bump(state, "safety_check", {
            "safety": result, "draft_steps": result["revised_steps"], "status": status,
        })


# ---------------- 5. 人工审核（interrupt） ----------------
def review_node(state: dict) -> dict:
    """人工审核节点：LangGraph 显式 interrupt，审核结论回写 State 并持久化。"""
    need_review = (state.get("confidence", {}).get("requires_review", False)
                   or state.get("safety", {}).get("blocked", False)
                   or state.get("safety", {}).get("requires_approval", False))
    with node_span(state["trace_id"], "human_review") as span:
        # 安全门禁拦截：无论是否自动审核，都不得输出违规维修指引
        if state.get("safety", {}).get("blocked"):
            review = {"status": "REJECTED", "decision": "reject", "reviewer": "安全门禁",
                      "comment": "维修方案违反电气安全红线，已拦截，不输出维修指引",
                      "timestamp": datetime.now().isoformat(), "simulated": False}
        elif need_review and not state.get("auto_review", True):
            # 真正的人工中断：恢复时通过 Command(resume=...) 传入审核结论
            payload = {
                "reason": "低置信度或高风险作业需专家审核",
                "confidence": state.get("confidence", {}),
                "violations": state.get("safety", {}).get("violations", []),
                "suggested_causes": [c["candidate"] for c in state.get("candidate_causes", [])[:3]],
            }
            decision = interrupt(payload)
            review = {
                "status": "APPROVED" if decision.get("decision") == "approve" else "REJECTED",
                "decision": decision.get("decision", "reject"),
                "reviewer": decision.get("reviewer", "未署名"),
                "comment": decision.get("comment", ""),
                "timestamp": datetime.now().isoformat(),
                "simulated": False,
            }
        elif need_review:
            # 演示模式：低置信度不自动形成确定性结论，保持待专家审核；高风险作业模拟主管审批
            if state.get("confidence", {}).get("requires_review", False):
                review = {"status": "PENDING_EXPERT", "decision": "pending", "reviewer": "待指派专家",
                          "comment": "置信度低于 0.75，不形成确定性结论，维修建议仅供参考，须专家审核",
                          "timestamp": datetime.now().isoformat(), "simulated": True}
            else:
                review = {"status": "APPROVED", "decision": "approve", "reviewer": "王主管（演示模拟）",
                          "comment": "演示环境自动模拟审核；生产环境须由真实专家确认",
                          "timestamp": datetime.now().isoformat(), "simulated": True}
        else:
            review = {"status": "AUTO_PASSED", "decision": "approve", "reviewer": "系统自动校验",
                      "comment": "置信度达到自动通过阈值且安全校验通过",
                      "timestamp": datetime.now().isoformat(), "simulated": False}
        span["evidence_digest"] = f"review={review['status']}"
        return _bump(state, "human_review", {"review": review})


# ---------------- 6. 结构化输出 ----------------
def output_node(state: dict) -> dict:
    """强制 JSON 结构化输出：Pydantic 校验 + 安全二次校验 + 记忆写入。"""
    with node_span(state["trace_id"], "structured_output") as span:
        graph = state.get("graph_result", {})
        blocked = state.get("safety", {}).get("blocked", False)
        review = state.get("review") or {
            "status": {"AUTO_PASS": "AUTO_PASSED", "HUMAN_CONFIRM": "PENDING_CONFIRM"}.get(
                state.get("confidence", {}).get("decision", ""), "EXPERT_REVIEW"),
            "decision": "pending" if state.get("confidence", {}).get("decision") == "HUMAN_CONFIRM"
                        else "approve",
            "reviewer": "系统自动校验",
            "comment": "置信度达到自动通过阈值且安全校验通过",
            "simulated": False,
        }
        approved = review.get("status") in ("APPROVED", "AUTO_PASSED")
        fault_code = state.get("fault_code", "UNKNOWN")

        root_causes = [RootCause(
            candidate=cause["candidate"], status=cause.get("status", "待检测确认"),
            support_evidence=cause.get("case_refs", []), verification=cause.get("verification", ""),
        ) for cause in state.get("candidate_causes", [])[:3]]

        spares = []
        if not blocked:
            for item in get_kg().spare_plan(fault_code):
                spares.append(RequiredSpare(part_no=item["part_no"], name=item["name"],
                                            quantity=item.get("quantity", 1),
                                            stock_status="PENDING_CHECK"))

        steps = [] if blocked else [RepairStep(**step) for step in state.get("draft_steps", [])]
        hours = {"P1": 2.5, "P2": 1.5, "P3": 1.0}.get(get_kg().severity(fault_code), 2.0)

        diagnosis = DiagnosisOutput(
            fault_classification=FaultClassification(
                device_id=state.get("device_id", ""), device_name=state.get("device_name", ""),
                site=state.get("site", ""), fault_type=state.get("fault_name") or "未识别故障",
                fault_code=fault_code, root_cause=root_causes,
            ),
            confidence_score=state.get("confidence", {}).get("score", 0.0),
            confidence_basis=state.get("confidence", {}),
            evidence_sources=[EvidenceItem(**item) for item in state.get("evidence", [])],
            repair_steps_with_safety=steps,
            required_spares=spares,
            estimated_hours_and_level=HoursAndLevel(
                estimated_hours=hours, urgency_level=get_kg().severity(fault_code),
                assignee_skill_required="具备低压电气作业资质、熟悉变频器调试的维修人员",
            ),
            diagnosis_summary=state.get("summary_text", ""),
            confirmed_facts=state.get("confirmed_facts", []),
            pending_verification=state.get("pending_verification", []),
            safety_check={"passed": state.get("safety", {}).get("passed", False),
                          "violations": state.get("safety", {}).get("violations", []),
                          "regenerated": state.get("safety", {}).get("regenerated", False),
                          "requires_approval": state.get("safety", {}).get("requires_approval", False)},
            review=review,
            data_authenticity={"scada": state.get("scada", {}).get("data_status", "UNAVAILABLE"),
                               "knowledge": "HISTORY",
                               "is_mock": str(state.get("scada", {}).get("data_status")
                                              in ("MOCK", "FALLBACK"))},
            trace_id=state["trace_id"], session_id=state["session_id"],
            agent_mode=state.get("mode", "single"),
        )
        payload = diagnosis.model_dump()

        # 输出前二次安全校验：异常则不允许输出步骤
        if steps:
            ok, violations = get_safety_guard().check_output(payload)
            if not ok:
                payload["repair_steps_with_safety"] = []
                payload["safety_check"]["passed"] = False
                payload["safety_check"]["violations"] += violations

        # 记忆写入：仅审核通过才沉淀长期记忆，避免污染知识资产
        memory = get_memory()
        if approved and not blocked:
            memory.save_diagnosis({**state, "diagnosis": payload})
        else:
            memory.episodic.append(state.get("device_id", ""), state["session_id"],
                                   payload.get("diagnosis_summary", ""), {"review": review})
        get_governor().save(state["raw_query"], payload, count_tokens(str(payload)))

        span["evidence_digest"] = f"json_valid=True, steps={len(payload['repair_steps_with_safety'])}"
        return _bump(state, "structured_output", {
            "diagnosis": payload,
            "status": "BLOCKED" if blocked else "COMPLETED",
        })
