"""多智能体协作（工单03-3 项2）：诊断 / 备件 / 派工 3 Agent + Supervisor + 结构化 Handoff。

与单 Agent（graph.py）并存：
  - config="single"（默认）→ 单 LangGraph 工作流（已端到端验证，时延/Token 最优）
  - config="multi"         → Supervisor 编排 3 Agent 交接，可扩展/可替换子 Agent
选型对比见 docs/多智能体选型报告.md。本模块复用 graph.py 的节点函数，保证行为一致、不重复实现。
"""
from __future__ import annotations

import time
import uuid

from industrial_diag.agent.graph import (
    _trace_entry,
    classify_intent,
    diagnose,
    dispatch_eam,
    end_node,
    fetch_scada,
    generate_workorder,
    memory_sediment,
    query_erp,
    retrieve,
)
from industrial_diag.agent.state import AgentState
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

MAX_STEPS = 8  # 工单03-3：Supervisor 最大交接/步骤 ≤8


def _merge(state: dict, upd: dict) -> None:
    """把节点返回的更新合并进共享 state（trace 追加，其余覆盖）。"""
    for k, v in upd.items():
        if k == "trace":
            state["trace"] = state.get("trace", []) + (v or [])
        else:
            state[k] = v


def _handoff(state: dict, step: int, from_agent: str, to_agent: str,
             reason: str, payload: dict | None = None) -> None:
    """记录一次结构化交接（Handoff），并写入 trace 供全链路审计。"""
    payload = payload or {}
    record = {
        "step": step,
        "from": from_agent,
        "to": to_agent,
        "reason": reason,
        "payload_keys": sorted(payload.keys()),
        "ts": time.time(),
    }
    state.setdefault("handoffs", []).append(record)
    state["trace"].append(_trace_entry(
        f"handoff#{step}:{from_agent}->{to_agent}", from_agent, reason, 0.0,
        payload_keys=record["payload_keys"]))


def _finish(state: dict, reason: str) -> dict:
    """达到最大步数或异常时中止：转人工，沉淀记忆，结束。"""
    state.setdefault("errors", []).append(reason)
    state["needs_human"] = True
    state["trace"].append(_trace_entry("supervisor.abort", state.get("query"), {"reason": reason}))
    try:
        _merge(state, memory_sediment(state))
    except Exception:  # noqa: BLE001
        pass
    _merge(state, end_node(state))
    return state


def run_multi_agent(query: str, session_id: str | None = None) -> dict:
    """Supervisor 编排：diagnosis → spare → dispatch，结构化交接 ≤8 步。"""
    session_id = session_id or f"sess-{uuid.uuid4().hex[:8]}"
    state: AgentState = {"session_id": session_id, "query": query, "config": "multi",
                         "trace": [], "handoffs": [], "errors": []}
    state["trace"].append(_trace_entry(
        "supervisor.start", query,
        {"agents": ["diagnosis", "spare", "dispatch"], "max_steps": MAX_STEPS}))

    step = 0

    def bump() -> int:
        nonlocal step
        step += 1
        return step

    # ---- Agent 1: 诊断 Agent（意图→检索→SCADA→6 要素诊断+安全门禁）----
    _merge(state, classify_intent(state))
    _merge(state, retrieve(state))
    _merge(state, fetch_scada(state))
    _merge(state, diagnose(state))
    _handoff(state, bump(), "diagnosis", "spare",
             "诊断完成，需查询备件库存以支撑维修方案", {"diagnosis": state.get("diagnosis")})
    if step >= MAX_STEPS:
        return _finish(state, "达到最大交接步数，转人工审核")

    # ---- Agent 2: 备件 Agent（ERP 库存查询 + 缺件预警）----
    _merge(state, query_erp(state))
    needs_human = bool(state.get("needs_human"))
    _handoff(state, bump(), "spare", "dispatch",
             "备件库存已查；" + ("生成工单并自动派工" if not needs_human else "需人工审核，仅生成工单不自动派工"),
             {"erp_stock": state.get("erp_stock")})
    if step >= MAX_STEPS:
        return _finish(state, "达到最大交接步数，转人工审核")

    # ---- Agent 3: 派工 Agent（生成工单 → EAM 派工，受置信度/安全门控）----
    _merge(state, generate_workorder(state))
    if not needs_human:
        _merge(state, dispatch_eam(state))
    else:
        state["trace"].append(_trace_entry(
            "dispatch.skipped", (state.get("workorder_draft") or {}).get("workorder_id"),
            {"reason": "needs_human_review，不自动派工"}))
    _handoff(state, bump(), "dispatch", "supervisor",
             "工单与派工阶段完成，沉淀记忆",
             {"workorder_id": (state.get("workorder_draft") or {}).get("workorder_id")})

    # ---- 记忆沉淀 + 结束 ----
    _merge(state, memory_sediment(state))
    _merge(state, end_node(state))
    handoffs = state.get("handoffs", [])
    state["trace"].append(_trace_entry(
        "supervisor.end", query,
        {"handoffs": len(handoffs), "max_steps": MAX_STEPS, "within_limit": len(handoffs) <= MAX_STEPS}))
    logger.info("Multi-Agent 完成 session=%s handoffs=%d confidence=%s needs_human=%s",
                session_id, len(handoffs), state.get("confidence"), state.get("needs_human"))
    return state
