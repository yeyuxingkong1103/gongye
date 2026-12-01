# -*- coding: utf-8 -*-
"""推理节点：Prompt 构造/压缩 → LLM → Schema → 安全校验 → 置信度 → 人工审核 → 输出。"""
from __future__ import annotations

import json

from langgraph.types import interrupt

from ..common.schema_guard import ConstrainedBuilder, SchemaValidationError
from ..common.utils import now_iso
from ..common.tracing import get_current_trace
from .prompt_builder import build_prompt


def reason_node(state, config):
    runtime = config["configurable"]["runtime"]
    prompt, stats = build_prompt(state, config)
    context = {
        "device_id": state.get("device_id"), "session_id": state.get("session_id"),
        "query": state.get("raw_query"), "normalized_query": state.get("normalized_query"),
        "entities": state.get("entities"), "hits": state.get("rag_hits"),
        "graph": state.get("graph_result"), "scada": state.get("scada"),
        "fused": state.get("fused"),
        "confidence": {"score": 0.5},
        "safety": state.get("safety") or {},
        "memory": state.get("memory_hits"), "prompt_version": runtime.prompt["version"],
    }
    response = runtime.llm.generate(context, prompt, runtime.schema.schema)
    draft = ConstrainedBuilder.build(response.data)
    try:
        diagnosis = runtime.schema.enforce(draft, draft)
    except SchemaValidationError:
        diagnosis = runtime.schema.enforce(draft, draft)
    stats.update({"llm_input_tokens": response.input_tokens,
                  "llm_output_tokens": response.output_tokens,
                  "llm_backend": response.backend, "llm_model": response.model,
                  "llm_calls": response.calls, "llm_latency_ms": response.latency_ms,
                  "guided": response.guided})
    return {"diagnosis": diagnosis, "prompt_stats": stats,
            "_tokens_in": response.input_tokens, "_tokens_out": response.output_tokens,
            "evidence_summary": f"root_causes={len(diagnosis['fault_classification']['root_cause'])}"}


def safety_check_node(state, config):
    runtime = config["configurable"]["runtime"]
    diagnosis = dict(state.get("diagnosis") or {})
    safety = runtime.safety.validate(diagnosis.get("repair_steps_with_safety", []),
                                     {"query": state.get("raw_query", ""),
                                      "review": state.get("review") or {},
                                      "device_id": state.get("device_id", "")})
    return {"safety": safety,
            "evidence_summary": f"compliant={safety['compliant']} high_risk={safety['high_risk']}"}


def safety_regen_node(state, config):
    """不合规时重生成：补全/前置 LOTO，重新校验；仍不合规则转人工。"""
    runtime = config["configurable"]["runtime"]
    diagnosis = dict(state.get("diagnosis") or {})
    steps = list(diagnosis.get("repair_steps_with_safety") or [])
    loto = next((s for s in steps if all(k in s.get("action", "") for k in
                                         ("停电", "验电", "放电", "挂接地线", "挂牌上锁"))), None)
    if loto:
        steps.remove(loto)
    else:
        loto = {"action": runtime.llm.SAFETY_STEP, "is_safety_warning": True,
                "rule_ids": ["RED-01", "RED-03", "RED-04", "RED-05", "RED-06"]}
    loto["is_safety_warning"] = True
    steps = [loto] + [s for s in steps if s is not loto]
    for idx, step in enumerate(steps, start=1):
        step["step_order"] = idx
    diagnosis["repair_steps_with_safety"] = steps
    safety = runtime.safety.validate(steps, {"query": state.get("raw_query", ""),
                                             "review": state.get("review") or {},
                                             "device_id": state.get("device_id", "")})
    regen = int(state.get("regen_count", 0)) + 1
    return {"diagnosis": diagnosis, "safety": safety, "regen_count": regen,
            "evidence_summary": f"regenerated#{regen} compliant={safety['compliant']}"}


def confidence_node(state, config):
    runtime = config["configurable"]["runtime"]
    diagnosis = dict(state.get("diagnosis") or {})
    spares = diagnosis.get("required_spares") or []
    confidence = runtime.confidence.score(
        state.get("rag_hits") or [], state.get("entities") or {},
        state.get("graph_result") or {}, state.get("scada") or {},
        spares, state.get("safety") or {}, state.get("memory_hits") or [],
        (state.get("fused") or {}).get("conflicts") or [])
    diagnosis["confidence_score"] = confidence["score"]
    return {"confidence": confidence, "diagnosis": diagnosis,
            "evidence_summary": f"confidence={confidence['score']} review={confidence['review_required']}"}


def review_decision_node(state, config):
    runtime = config["configurable"]["runtime"]
    confidence = state.get("confidence") or {}
    safety = state.get("safety") or {}
    reasons: list = []
    if state.get("budget_exceeded"):
        reasons.append("BUDGET_EXCEEDED")
    if confidence.get("review_required"):
        reasons.append("LOW_CONFIDENCE")
    if safety.get("high_risk") and not safety.get("approval_approved"):
        reasons.append("HIGH_RISK")
    if not safety.get("compliant"):
        reasons.append("SAFETY_VIOLATION")
    if (state.get("permission") or {}).get("dispatch_blocked"):
        reasons.append("PERMISSION_DENIED")
    required = bool(reasons)
    payload = {
        "session_id": state.get("session_id"), "device_id": state.get("device_id"),
        "trace_id": state.get("trace_id"), "reasons": reasons,
        "confidence": confidence.get("score"), "threshold": confidence.get("threshold"),
        "high_risk": safety.get("high_risk"), "safety_violations": safety.get("violations"),
        "diagnosis_draft": state.get("diagnosis"), "created_at": now_iso(),
        "required_role": "supervisor", "note": "低置信度/高风险/安全异常必须人工审核，未确认不得进入03-4",
    }
    return {"review_required": required,
            "review": {"status": "PENDING" if required else "NOT_REQUIRED",
                       "reasons": reasons, "payload": payload},
            "evidence_summary": f"review_required={required} reasons={reasons}"}


async def human_review_node(state, config):
    runtime = config["configurable"]["runtime"]
    mode = config["configurable"].get("mode", "interactive")
    payload = (state.get("review") or {}).get("payload") or {}
    if mode == "eval":
        decision = {"reviewer": "AUTO_EVAL", "role": "system", "approved": True,
                    "comment": "批量评测自动放行（不写长期记忆、不允许派工）",
                    "reviewed_at": now_iso(), "status": "AUTO_EVAL_APPROVED"}
        real_approval = False
    else:
        from langchain_core.runnables.config import var_child_runnable_config

        token = var_child_runnable_config.set(config)
        try:
            decision = interrupt(payload)
        finally:
            var_child_runnable_config.reset(token)
        decision = {**(decision or {}), "reviewed_at": now_iso()}
        decision["status"] = "APPROVED" if decision.get("approved") else "REJECTED"
        real_approval = bool(decision.get("approved")) and decision.get("role") in {
            "supervisor", "admin", "主管", "管理员"}
    approved = bool(decision.get("approved"))
    memory_result = {"written": 0}
    if approved and real_approval:
        memory_result = runtime.memory.write_long_term(state, state.get("diagnosis") or {}, True)
    memory_result_epi = runtime.memory.record_episode(state, state.get("diagnosis") or {}, approved)
    safety = runtime.safety.validate((state.get("diagnosis") or {}).get("repair_steps_with_safety", []),
                                     {"query": state.get("raw_query", ""),
                                      "review": decision,
                                      "device_id": state.get("device_id", "")})
    return {"review": {**(state.get("review") or {}), **decision,
                       "memory": memory_result, "episodic": memory_result_epi},
            "safety": safety,
            "final_status": "REVIEW_APPROVED" if approved else "REVIEW_REJECTED",
            "evidence_summary": f"review={decision.get('status')}"}


def output_node(state, config):
    runtime = config["configurable"]["runtime"]
    diagnosis = dict(state.get("diagnosis") or {})
    safety = state.get("safety") or {}
    confidence = state.get("confidence") or {}
    review = state.get("review") or {}
    status = state.get("final_status", "RUNNING")
    if status in {"RUNNING", "REVIEW_APPROVED"}:
        status = "COMPLETED"
    if review.get("status") == "AUTO_EVAL_APPROVED" and state.get("review_required"):
        status = "WAITING_REVIEW"
    if not safety.get("compliant"):
        diagnosis["repair_steps_with_safety"] = [{
            "step_order": 1, "is_safety_warning": True,
            "action": "安全红线校验未通过，拒绝输出维修指引；请停止作业并联系安全主管复核。",
            "rule_ids": [v.get("rule_id", "") for v in safety.get("violations", [])],
        }]
        status = "SAFETY_BLOCKED"
    dispatch_allowed = bool(safety.get("dispatch_allowed") and
                            review.get("status") == "APPROVED")
    output_meta = {
        "trace_id": state.get("trace_id"), "session_id": state.get("session_id"),
        "device_id": state.get("device_id"), "steps": state.get("steps"),
        "tool_calls": state.get("tool_calls"), "max_steps": state.get("max_steps"),
        "max_tool_calls": state.get("max_tool_calls"),
        "budget_exceeded": state.get("budget_exceeded"),
        "confidence": confidence, "safety": safety, "review": review,
        "review_required": state.get("review_required"),
        "memory": state.get("memory"), "prompt": state.get("prompt_stats"),
        "model": {"backend": (state.get("prompt_stats") or {}).get("llm_backend"),
                  "model": (state.get("prompt_stats") or {}).get("llm_model"),
                  "prompt_version": runtime.prompt["version"],
                  "prompt_sha1": runtime.prompt["sha1"], "schema_sha1": runtime.schema_meta["sha1"],
                  "commit_sha": runtime.commit_sha},
        "data_sources": {**(state.get("scada") or {}).get("quality_summary", {}),
                         "data_status": (state.get("scada") or {}).get("data_status", "NOT_APPLICABLE"),
                         "provenance": (state.get("fused") or {}).get("data_provenance", {})},
        "fused": state.get("fused"), "intent": state.get("intent"),
        "injections": state.get("injections"), "permission": state.get("permission"),
        "dispatch_allowed": dispatch_allowed, "can_enter_03_4": dispatch_allowed,
        "final_status": status, "handoffs": state.get("handoffs") or [],
        "handoff_count": state.get("handoff_count", 0),
    }
    output = {"diagnosis": diagnosis, "meta": output_meta}
    if (config["configurable"].get("prompt_mode") == "compress+cache" and
            status not in {"SAFETY_BLOCKED"} and not state.get("review_required")):
        runtime.cache.put_diagnosis(state.get("normalized_query") or state.get("raw_query", ""),
                                    {"output": output, "trace_id": state.get("trace_id")},
                                    namespace="diagnosis",
                                    tokens=(state.get("prompt_stats") or {}).get("prompt_tokens", 0))
    runtime.memory.add_turn(state.get("session_id", "S"), "assistant",
                            json.dumps(diagnosis, ensure_ascii=False)[:600],
                            {"trace_id": state.get("trace_id")})
    recorder = get_current_trace() or runtime.trace
    recorder.set_metadata(session_id=state.get("session_id"), device_id=state.get("device_id"),
                          confidence=confidence.get("score"), review_required=state.get("review_required"),
                          prompt_version=runtime.prompt["version"])
    trace_path = recorder.persist_jsonl()
    output_meta["trace_file"] = trace_path
    output_meta["trace_summary"] = {k: v for k, v in recorder.summarize().items() if k != "spans"}
    return {"output": output, "final_status": status,
            "evidence_summary": f"final={status} dispatch={dispatch_allowed}"}


def rejected_node(state, config):
    runtime = config["configurable"]["runtime"]
    diagnosis = {"fault_classification": {
        "device_id": state.get("device_id", ""), "fault_type": "人工审核未通过，未输出维修指引",
        "fault_code": (state.get("entities") or {}).get("fault_code", ""),
        "root_cause": [{"candidate": "审核未通过，待现场补充验证", "status": "待验证",
                        "support": [], "confidence": 0.0}]},
        "confidence_score": float((state.get("confidence") or {}).get("score", 0)),
        "evidence_sources": [{"source": "HUMAN_REVIEW", "evidence_type": "SAFETY_RULE"}],
        "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": True,
                                      "action": "审核未通过，禁止作业；请重新提交完整证据或联系安全主管。",
                                      "rule_ids": []}],
        "required_spares": [],
        "estimated_hours_and_level": {"estimated_hours": 1.0, "urgency_level": "P2",
                                      "assignee_skill_required": "待重新评估"}}
    output = {"diagnosis": diagnosis, "meta": {
        "trace_id": state.get("trace_id"), "session_id": state.get("session_id"),
        "review": state.get("review"), "final_status": "REVIEW_REJECTED",
        "dispatch_allowed": False, "can_enter_03_4": False,
        "confidence": state.get("confidence"), "safety": state.get("safety")}}
    recorder = get_current_trace()
    if recorder is not None:
        recorder.persist_jsonl()
    return {"output": output, "final_status": "REVIEW_REJECTED",
            "evidence_summary": "rejected"}
