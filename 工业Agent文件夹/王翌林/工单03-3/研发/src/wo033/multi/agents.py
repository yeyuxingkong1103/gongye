# -*- coding: utf-8 -*-
"""多 Agent 节点：Supervisor 调度 + 诊断/备件/派工 专业 Agent + 冲突仲裁。"""
from __future__ import annotations

import json

from ..agent.context import get_agent_options, node_config
from ..agent.graph_single import build_single_graph
from ..agent.state import new_state
from ..common.utils import now_iso
from ..multi.erp_mock import EAMMock, ERPMock
from ..multi.handoff import HandoffManager


def _handoff_mgr(runtime):
    return HandoffManager(int(runtime.config.get("max_handoffs", 8)))


def supervisor_plan(state, config):
    runtime = config["configurable"]["runtime"]
    return {
        "supervisor": {"plan": ["diagnosis_agent", "spare_agent", "dispatch_agent"],
                       "assignments": [{"to": "diagnosis_agent", "task": "根因推理与安全步骤"},
                                       {"to": "spare_agent", "task": "ERP 库存与调拨"},
                                       {"to": "dispatch_agent", "task": "EAM 工单与人员匹配"}],
                       "status": "DISPATCHED", "started_at": now_iso(),
                       "config_version": runtime.config["config_version"]},
        "agents": {**(state.get("agents") or {}), "supervisor": {"status": "RUNNING"}},
        "_tool_calls": 0,
        "evidence_summary": "supervisor plan dispatched",
    }


async def diagnosis_agent(state, config):
    runtime = config["configurable"]["runtime"]
    options = get_agent_options()
    # 复用单体图（eval 模式避免嵌套中断，最终由 Supervisor 统一审核）
    app = build_single_graph(runtime, mode="eval", prompt_mode=options.get("prompt_mode", "none"),
                             checkpointer_kind="memory", scenario=options.get("scenario"))
    thread_id = f"{state.get('session_id')}-diag"
    inner_state = new_state(session_id=thread_id, thread_id=thread_id,
                            device_id=state.get("device_id"), user_role=state.get("user_role"),
                            raw_query=state.get("raw_query"), trace_id=state.get("trace_id"),
                            max_steps=12, max_tool_calls=12)
    # 子图必须继承 runtime/mode 等 config，否则节点拿不到依赖且会误触发人工中断
    inner_cfg = {"configurable": {"thread_id": thread_id, "mode": "eval",
                                  "prompt_mode": options.get("prompt_mode", "none"),
                                  "scenario": options.get("scenario"), "runtime": runtime},
                 "recursion_limit": 60}
    await app.ainvoke(inner_state, inner_cfg)
    values = dict((await app.aget_state(inner_cfg)).values)
    mgr = _handoff_mgr(runtime)
    new_state_ctx = {**state, **{k: values.get(k, state.get(k)) for k in
                                ("diagnosis", "confidence", "safety", "fused", "scada",
                                 "rag_hits", "graph_result", "entities", "memory_hits")}}
    handoff = mgr.build("diagnosis_agent", "spare_agent",
                        "根因与所需备件已确定，转备件 Agent 校验库存与调拨", new_state_ctx,
                        extra={"required_spares": values.get("diagnosis", {}).get("required_spares", [])})
    result = mgr.append(state.get("handoffs") or [], handoff)
    return {
        "diagnosis": values.get("diagnosis"), "confidence": values.get("confidence"),
        "safety": values.get("safety"), "fused": values.get("fused"),
        "scada": values.get("scada"), "rag_hits": values.get("rag_hits"),
        "graph_result": values.get("graph_result"), "entities": values.get("entities"),
        "memory_hits": values.get("memory_hits"),
        "agents": {**(state.get("agents") or {}), "diagnosis_agent": {
            "status": "DONE", "confidence": (values.get("confidence") or {}).get("score"),
            "root_causes": len((values.get("diagnosis") or {}).get("fault_classification", {}).get("root_cause", []))}},
        "handoffs": result["handoffs"], "handoff_count": result.get("count", 0),
        "_extra_steps": 0,
        "_tool_calls": int(values.get("tool_calls", 0)),
        "_tokens_in": int((values.get("prompt_stats") or {}).get("llm_input_tokens", 0)),
        "_tokens_out": int((values.get("prompt_stats") or {}).get("llm_output_tokens", 0)),
        "evidence_summary": result.get("summary", ""),
    }


def spare_agent(state, config):
    runtime = config["configurable"]["runtime"]
    erp = ERPMock()
    diagnosis = state.get("diagnosis") or {}
    spares = diagnosis.get("required_spares") or []
    checks = [erp.query_stock(s.get("part_no", "")) for s in spares]
    transfers = [erp.transfer_plan(s.get("part_no", "")) for s in spares]
    mgr = _handoff_mgr(runtime)
    handoff = mgr.build("spare_agent", "dispatch_agent",
                        "库存校验完成，转派工 Agent 匹配资质人员并创建待审批工单",
                        state, extra={"spare_checks": checks})
    result = mgr.append(state.get("handoffs") or [], handoff)
    return {
        "agents": {**(state.get("agents") or {}), "spare_agent": {
            "status": "DONE", "checks": checks, "transfers": transfers,
            "data_status": "MOCK", "source": "ERP-MOCK"}},
        "handoffs": result["handoffs"], "handoff_count": result.get("count", 0),
        "_tool_calls": 2,
        "evidence_summary": result.get("summary", ""),
    }


def dispatch_agent(state, config):
    runtime = config["configurable"]["runtime"]
    eam = EAMMock()
    diagnosis = state.get("diagnosis") or {}
    safety = state.get("safety") or {}
    skill = diagnosis.get("estimated_hours_and_level", {}).get("assignee_skill_required", "")
    review = state.get("review") or {}
    match = eam.match_technician(skill, bool(safety.get("high_risk")))
    workorder = eam.create_workorder(diagnosis, bool(safety.get("high_risk")),
                                     bool(review.get("approved")))
    mgr = _handoff_mgr(runtime)
    handoff = mgr.build("dispatch_agent", "supervisor",
                        "派工匹配与工单已生成，交回 Supervisor 做冲突仲裁与最终审核", state,
                        extra={"workorder": workorder, "technician": match})
    result = mgr.append(state.get("handoffs") or [], handoff)
    return {
        "agents": {**(state.get("agents") or {}), "dispatch_agent": {
            "status": "DONE", "technician_match": match, "workorder": workorder,
            "data_status": "MOCK", "source": "EAM-MOCK",
            "dispatch_blocked": bool(workorder.get("blocked_reason"))}},
        "handoffs": result["handoffs"], "handoff_count": result.get("count", 0),
        "_tool_calls": 2,
        "evidence_summary": result.get("summary", ""),
    }


def supervisor_arbitrate(state, config):
    """诊断 vs 备件冲突仲裁：备件缺货不得改变根因结论，也不得跳过安全/审批。"""
    runtime = config["configurable"]["runtime"]
    diagnosis = dict(state.get("diagnosis") or {})
    agents = state.get("agents") or {}
    spare = (agents.get("spare_agent") or {}).get("checks", [])
    dispatch = (agents.get("dispatch_agent") or {}).get("workorder", {})
    conflicts, decisions = [], []
    for check in spare:
        part_no = check.get("part_no")
        stock = check.get("stock_status")
        for item in diagnosis.get("required_spares", []):
            if item.get("part_no") == part_no:
                item["stock_status"] = "IN_STOCK" if stock == "IN_STOCK" else (
                    "OUT_OF_STOCK" if stock == "OUT_OF_STOCK" else "PENDING_CHECK")
        if stock != "IN_STOCK":
            conflicts.append({"type": "SPARE_SHORTAGE", "part_no": part_no,
                              "description": f"备件 {part_no} 库存不足/需调拨",
                              "sources": ["DIAGNOSIS_AGENT", "SPARE_AGENT"]})
            decisions.append(f"{part_no} 采用调拨/采购方案，但必须先完成检测确认，不得因缺件跳过 LOTO 与审批")
    if dispatch.get("status") == "PENDING_SUPERVISOR_APPROVAL":
        decisions.append("高风险工单保持 PENDING_SUPERVISOR_APPROVAL，未获主管审批不得派工")
    arbitration = {"conflicts": conflicts, "decisions": decisions,
                   "basis": "安全校验 > 现场数据 > 图谱 > 检索相似案例；备件结论不覆盖根因与安全结论",
                   "at": now_iso(), "handoff_count": state.get("handoff_count", 0)}
    return {
        "supervisor": {**(state.get("supervisor") or {}), "status": "ARBITRATED",
                       "arbitration": arbitration},
        "diagnosis": diagnosis,
        "evidence_summary": f"arbitration_conflicts={len(conflicts)}",
    }


def multi_output(state, config):
    from ..agent.nodes_reasoning import output_node

    result = output_node(state, config)
    output = result.get("output") or {}
    meta = output.get("meta") or {}
    meta.update({"architecture": "multi-agent", "supervisor": state.get("supervisor"),
                 "agents": state.get("agents"), "handoffs": state.get("handoffs"),
                 "handoff_count": state.get("handoff_count", 0),
                 "agent_context_complete": all(h.get("context_complete")
                                               for h in (state.get("handoffs") or []))})
    meta["dispatch_allowed"] = bool(meta.get("dispatch_allowed")) and not (
        (state.get("agents") or {}).get("dispatch_agent", {}).get("dispatch_blocked"))
    meta["can_enter_03_4"] = meta["dispatch_allowed"]
    output["meta"] = meta
    return {**result, "output": output,
            "evidence_summary": f"multi final handoffs={state.get('handoff_count', 0)}"}
