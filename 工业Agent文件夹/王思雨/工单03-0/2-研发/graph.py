# ruff: noqa: I001, E301, E302, E303
"""诊断 Agent 主图（工单03-3）：LangGraph StateGraph + MemorySaver。
节点链路：
  classify_intent → retrieve → fetch_scada → diagnose → query_erp → generate_workorder → (dispatch_eam | 跳过)
       → memory_sediment → END
安全门禁内联于节点：
  - diagnose：LLM 6 要素 + Schema/LOTO 自愈重试 ≤3（见 diagnose.py）
  - confidence_gate：置信度<0.75 或高风险 → needs_human → 不自动派工，但仍生成工单供人工审核
  - dispatch_eam 仅在 needs_human=False 时执行；每节点写 trace 支撑工单05 全链路监控。
"""
from __future__ import annotations
import time
import uuid
from typing import Any
from industrial_diag.agent.diagnose import _evidence_text, run_diagnosis
from industrial_diag.agent.memory import get_memory
from industrial_diag.agent.state import AgentState
from industrial_diag.agent.tools.eam import dispatch_workorder
from industrial_diag.agent.tools.erp import query_spare_stock
from industrial_diag.agent.tools.scada import fetch_scada as _scada_fetch
from industrial_diag.llm.client import ChatMessage, get_llm
from industrial_diag.retrieval.hybrid import HybridRetriever
from industrial_diag.utils.logging import get_logger
logger = get_logger(__name__)
# 单例 retriever（BGE 加载慢，跨会话复用）
_retriever: HybridRetriever | None = None
def _get_retriever() -> HybridRetriever:
    global _retriever
    if _retriever is None:
        _retriever = HybridRetriever("hybrid")
    return _retriever
def _trace(state: AgentState, node: str, inp: Any, out: Any, latency_ms: float, **extra) -> dict:
    return _trace_entry(node, inp, out, latency_ms, **extra)
def _trace_entry(node: str, inp: Any, out: Any, latency_ms: float = 0.0, **extra) -> dict:
    return {"node": node, "input": _summarize(inp), "output": _summarize(out),
            "latency_ms": round(latency_ms, 1), "ts": time.time(), **extra}
def _summarize(x: Any, n: int = 300) -> Any:
    """trace 摘要：避免把大文本全量写入。"""
    if isinstance(x, str):
        return x[:n] + ("…" if len(x) > n else "")
    if isinstance(x, (list, dict)):
        import json
        try:
            s = json.dumps(x, ensure_ascii=False, default=str)
            return s[:n] + ("…" if len(s) > n else "")
        except Exception:  # noqa: BLE001
            return str(type(x))
    return x
# ============ 节点函数 ============
def classify_intent(state: AgentState) -> dict:
    t0 = time.perf_counter()
    query = state.get("query", "")
    llm = get_llm()
    msgs = [
        ChatMessage("system", "你是意图分类器。判断用户意图，只输出 JSON：{\"intent\":...,\"confidence\":...}。"
                              "可选意图：diagnose（故障诊断）、create_workorder（派工/工单）、"
                              "query_spare（查备件库存）、query_asset（查设备台账）、knowledge_qa（知识问答）。"),
        ChatMessage("user", f"用户输入：{query}"),
    ]
    try:
        obj = llm.complete_json(msgs) if hasattr(llm, "complete_json") else {}
    except Exception:  # noqa: BLE001
        obj = {}
    intent = (obj or {}).get("intent") or "diagnose"
    out = {"intent": intent, "intent_confidence": (obj or {}).get("confidence", 0.9)}
    trace = _trace(state, "classify_intent", query, out, (time.perf_counter() - t0) * 1000)
    return {"intent": intent, "trace": [trace]}
def retrieve(state: AgentState) -> dict:
    t0 = time.perf_counter()
    query = state.get("query", "")
    r = _get_retriever()
    res = r.retrieve_sync(query, top_k=3)
    rd = res.to_dict()
    st = rd.get("status", {}) or {}
    ev_text = _evidence_text(rd)
    total_ms = (time.perf_counter() - t0) * 1000
    traces = [_trace(state, "retrieve", query,
                     {"evidence_count": len(rd.get("evidence", [])),
                      "cache_hit": rd.get("cache_hit"),
                      "graph_evidence": bool(rd.get("graph_evidence"))},
                     total_ms, status=st)]
    # 检索子步骤 trace（可审计全链路）
    traces.append(_trace_entry("retrieve.rewrite", query,
                               {"rewritten_query": st.get("rewritten_query"),
                                "black_slang_mapped": st.get("black_slang_mapped")}))
    traces.append(_trace_entry("retrieve.dense", st.get("rewritten_query") or query,
                               {"dense_count": st.get("dense_count")}))
    traces.append(_trace_entry("retrieve.bm25", st.get("rewritten_query") or query,
                               {"bm25_count": st.get("bm25_count")}))
    traces.append(_trace_entry("retrieve.fusion", None, {"fusion": st.get("fusion")}))
    traces.append(_trace_entry("retrieve.rerank", None,
                               {"reranker_status": st.get("reranker_status"),
                                "top_evidence": [e.get("source_file") for e in rd.get("evidence", [])[:3]]}))
    traces.append(_trace_entry("retrieve.graph", st.get("graph_queried"),
                               {"graph_evidence": rd.get("graph_evidence")}))
    return {"retrieval_result": rd, "evidence_context": ev_text, "rewritten_query": res.rewritten_query,
            "trace": traces}
def fetch_scada(state: AgentState) -> dict:
    t0 = time.perf_counter()
    query = state.get("query", "")
    scada = _scada_fetch(query)
    trace = _trace(state, "fetch_scada", query, scada, (time.perf_counter() - t0) * 1000)
    return {"scada": scada, "trace": [trace]}
def diagnose(state: AgentState) -> dict:
    t0 = time.perf_counter()
    query = state.get("query", "")
    ev = state.get("evidence_context", "")
    scada = state.get("scada")
    rr = state.get("retrieval_result") or {}
    ge = rr.get("graph_evidence")
    device_type = ""
    if scada and isinstance(scada, dict):
        device_type = scada.get("device", "")
    result = run_diagnosis(query, ev, scada, ge, device_type=device_type)
    total_ms = (time.perf_counter() - t0) * 1000
    sc = result["safety_check"]
    traces = [_trace(state, "diagnose", {"query": query, "evidence_len": len(ev)},
                     {"confidence": result["confidence"], "needs_human": result["needs_human"],
                      "attempts": result["llm_attempts"]}, total_ms)]
    # 诊断子步骤 trace（安全门禁可审计）
    traces.append(_trace_entry("diagnose.llm_generate", query,
                               {"attempts": result["llm_attempts"],
                                "injection_blocked": sc.get("injection_blocked")}))
    traces.append(_trace_entry("diagnose.schema_validate", None,
                               {"schema_ok": sc.get("schema_ok"), "errors": result.get("errors")}))
    traces.append(_trace_entry("diagnose.loto_enforce", None,
                               {"loto_ok": sc.get("loto_ok"), "loto_reason": sc.get("loto_reason")}))
    traces.append(_trace_entry("diagnose.confidence_gate", result["confidence"],
                               {"needs_human": result["needs_human"], "high_risk": sc.get("high_risk"),
                                "gate_reason": sc.get("confidence_gate")}))
    return {"diagnosis": result["diagnosis"], "confidence": result["confidence"],
            "needs_human": result["needs_human"], "safety_check": result["safety_check"],
            "errors": result.get("errors", []), "trace": traces}
def query_erp(state: AgentState) -> dict:
    t0 = time.perf_counter()
    diag = state.get("diagnosis") or {}
    spares = [s.get("备件编号") for s in (diag.get("备件清单") or [])
              if isinstance(s, dict) and s.get("备件编号")]
    # 补充图谱/证据里的备件号
    rr = state.get("retrieval_result") or {}
    for e in rr.get("evidence", []) or []:
        if isinstance(e, dict):
            for sp in e.get("spares", []) or []:
                if sp and sp not in spares:
                    spares.append(sp)
    ge = rr.get("graph_evidence") or {}
    for sp in ge.get("spares", []) or []:
        if isinstance(sp, dict) and sp.get("spare") and sp["spare"] not in spares:
            spares.append(sp["spare"])
    stock = {}
    for sp in spares[:5]:
        stock[sp] = query_spare_stock(sp, warehouse="华东" if "华东" in (state.get("query") or "") else None)
    trace = _trace(state, "query_erp", spares, stock, (time.perf_counter() - t0) * 1000)
    return {"erp_stock": stock, "trace": [trace]}
def generate_workorder(state: AgentState) -> dict:
    t0 = time.perf_counter()
    diag = state.get("diagnosis") or {}
    scada = state.get("scada") or {}
    stock = state.get("erp_stock") or {}
    fd = diag.get("故障诊断", {}) if isinstance(diag, dict) else {}
    wo = {
        "workorder_id": f"WO-{int(time.time())}",
        "title": f"{fd.get('故障设备','设备')} {fd.get('故障代码','')} 故障维修工单",
        "fault_description": state.get("query", ""),
        "fault_code": fd.get("故障代码"),
        "device": fd.get("故障设备"),
        "root_cause": ((diag.get("根因分析") or {}).get("根因假设") or [None])[0],
        "diagnosis_confidence": state.get("confidence"),
        "repair_steps": ((diag.get("维修方案") or {}).get("维修步骤") or []),
        "estimated_hours": 4,
        "spare_parts": [{"part_no": k, "stock": v.get("stock"), "warehouse": v.get("warehouse")}
                        for k, v in stock.items()],
        "safety_loto_enforced": (state.get("safety_check") or {}).get("loto_ok", False),
        "needs_human_review": state.get("needs_human", False),
        "scada_alarm": scada.get("alarm_code") if isinstance(scada, dict) else None,
        "source": "agent_auto",
    }
    trace = _trace(state, "generate_workorder", {"confidence": state.get("confidence")}, wo,
                   (time.perf_counter() - t0) * 1000)
    return {"workorder_draft": wo, "trace": [trace]}
def dispatch_eam(state: AgentState) -> dict:
    t0 = time.perf_counter()
    wo = state.get("workorder_draft") or {}
    if state.get("needs_human"):
        out = {"skipped": True, "reason": "needs_human_review，不自动派工，转人工审核"}
        trace = _trace(state, "dispatch_eam", wo["workorder_id"], out, (time.perf_counter() - t0) * 1000)
        return {"dispatch_result": out, "trace": [trace]}
    area = "华东" if "华东" in (state.get("query") or "") else "default"
    result = dispatch_workorder(wo, area=area)
    trace = _trace(state, "dispatch_eam", wo.get("workorder_id"), result,
                   (time.perf_counter() - t0) * 1000)
    return {"dispatch_result": result, "trace": [trace]}
def memory_sediment(state: AgentState) -> dict:
    t0 = time.perf_counter()
    mem = get_memory()
    sid = state.get("session_id", "")
    sem_id = mem.sediment_semantic(sid, state.get("query", ""), state.get("diagnosis"),
                                   state.get("retrieval_result"), state.get("scada"))
    ep_id = mem.sediment_episodic(sid, state.get("trace", []), _final_answer(state))
    out = {"semantic_memory_id": sem_id, "episodic_memory_id": ep_id}
    trace = _trace(state, "memory_sediment", sid, out, (time.perf_counter() - t0) * 1000)
    return {"trace": [trace]}
def _final_answer(state: AgentState) -> dict:
    return {
        "intent": state.get("intent"),
        "confidence": state.get("confidence"),
        "needs_human": state.get("needs_human"),
        "safety_check": state.get("safety_check"),
        "workorder": state.get("workorder_draft"),
        "dispatch": state.get("dispatch_result"),
    }
def end_node(state: AgentState) -> dict:
    fa = _final_answer(state)
    trace = _trace_entry("end", state.get("query"), fa)
    return {"final_answer": fa, "trace": [trace]}
# ============ 路由 ============
def route_after_diagnose(state: AgentState) -> str:
    return "query_erp"  # 无论是否转人工，都查库存生成工单（人工审核用）
def route_after_workorder(state: AgentState) -> str:
    if state.get("needs_human"):
        return "memory_sediment"  # 转人工 → 跳过自动派工
    return "dispatch_eam"
# ============ 图构建 ============
def build_graph():
    try:
        from langgraph.checkpoint.memory import MemorySaver  # type: ignore
        from langgraph.graph import END, START, StateGraph  # type: ignore
        builder = StateGraph(AgentState)
        for name, fn in [("classify_intent", classify_intent), ("retrieve", retrieve),
                         ("fetch_scada", fetch_scada), ("diagnose", diagnose),
                         ("query_erp", query_erp), ("generate_workorder", generate_workorder),
                         ("dispatch_eam", dispatch_eam), ("memory_sediment", memory_sediment),
                         ("end", end_node)]:
            builder.add_node(name, fn)
        builder.add_edge(START, "classify_intent")
        builder.add_edge("classify_intent", "retrieve")
        builder.add_edge("retrieve", "fetch_scada")
        builder.add_edge("fetch_scada", "diagnose")
        builder.add_conditional_edges("diagnose", route_after_diagnose,
                                      {"query_erp": "query_erp"})
        builder.add_edge("query_erp", "generate_workorder")
        builder.add_conditional_edges("generate_workorder", route_after_workorder,
                                      {"dispatch_eam": "dispatch_eam",
                                       "memory_sediment": "memory_sediment"})
        builder.add_edge("dispatch_eam", "memory_sediment")
        builder.add_edge("memory_sediment", "end")
        builder.add_edge("end", END)
        return builder.compile(checkpointer=MemorySaver())
    except Exception as e:  # noqa: BLE001
        logger.warning("LangGraph 不可用，降级线性执行器: %s", e)
        return _LinearRunner()
class _LinearRunner:
    """LangGraph 不可用时的线性兜底执行器，保证 trace 可跑。"""
    def invoke(self, state: dict, config: dict | None = None) -> dict:  # noqa: ARG002
        s = dict(state)
        s.setdefault("trace", [])
        order = [classify_intent, retrieve, fetch_scada, diagnose,
                 query_erp, generate_workorder]
        if not s.get("needs_human"):
            order.append(dispatch_eam)
        order.append(memory_sediment)
        order.append(end_node)
        for fn in order:
            upd = fn(s)
            for k, v in upd.items():
                if k == "trace":
                    s["trace"] = s.get("trace", []) + v
                else:
                    s[k] = v
        return s
_graph = None
def get_graph_runner():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph
def run_diagnostic_agent(query: str, session_id: str | None = None,
                         config: str = "single") -> dict:
    """端到端运行诊断 Agent，返回最终状态（含 trace）。
    config="single"（默认）→ 单体 LangGraph 工作流（已端到端验证，时延/Token 最优）。
    config="multi"         → Supervisor 编排 诊断/备件/派工 3 Agent 结构化交接（工单03-3 项2）。
    两套实现并存，选型对比见 docs/多智能体选型报告.md。
    """
    if config == "multi":
        from industrial_diag.agent.multi import run_multi_agent  # 延迟导入，避免循环依赖
        return run_multi_agent(query, session_id)
    session_id = session_id or f"sess-{uuid.uuid4().hex[:8]}"
    state: AgentState = {"session_id": session_id, "query": query, "config": config,
                         "trace": [], "errors": []}
    runner = get_graph_runner()
    cfg = {"configurable": {"thread_id": session_id}}
    try:
        result = runner.invoke(state, config=cfg)
    except TypeError:
        result = runner.invoke(state)
    result["session_id"] = session_id
    logger.info("Agent 完成 session=%s nodes=%d confidence=%s needs_human=%s",
                session_id, len(result.get("trace", [])), result.get("confidence"),
                result.get("needs_human"))
    return result
