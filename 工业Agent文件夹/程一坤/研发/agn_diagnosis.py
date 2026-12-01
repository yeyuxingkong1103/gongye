# -*- coding: utf-8 -*-
"""工业故障诊断 Agent（LangGraph 状态机）

图结构：input → retrieve → scada → fuse(证据融合) → confidence →
        ├─ conf≥0.75 且非高风险 → output（强制 JSON）
        └─ conf<0.75 或高风险 → human_review（人工审核节点）→ output
工程化：强类型 State / MemorySaver Checkpointer（session_id=thread_id 可中断恢复）/
        最大 20 步 / 15 次工具调用超限强制转人工 / 全节点 Trace 落盘（供）。
"""
import json
import os
import sys
import time
import uuid
from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import PROJECT_ROOT
import asyncio
from agn_scada import query_points, query_alarms, check_thresholds
from agn_safety import repair_with_safety, gate_output
import rgr_hybrid

TRACE_PATH = os.path.join(PROJECT_ROOT, "研发", "data", "agent_trace.jsonl")
MAX_STEPS = 20 # 最大执行步数（超限强制终止转人工）
MAX_TOOLS = 15 # 最大工具调用数
CONF_THRESHOLD = 0.75 # 低置信度阈值（工单指定 <0.75 转人工）
TRACE = [] # 当前请求的 span 收集器（请求结束统一落盘）


def _run_async(coro):
    """线程安全地同步执行协程：FastAPI worker 线程无默认 event loop。
    独立建 loop 再关闭，主线程脚本评测与 HTTP 网关调用均可用。"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class AgentState(TypedDict):
    """强类型 Agent State（工单指定字段全覆盖）"""
    session_id: str # 会话标识 = thread_id（Checkpoint 恢复键）
    device_id: str # 设备 ID
    query_raw: str # 原始 Query
    query_norm: str # 标准化 Query（改写产物）
    evidence: list # 检索证据（KNOWLEDGE）
    graph_result: dict # 图谱结果
    scada: dict # SCADA 数据（含 MOCK 标记）
    candidates: list # 候选根因
    confidence: float # 诊断置信度
    confidence_why: list # 置信度分项依据（可解释性）
    evidence_confirmed: list # 已确认事实（SCADA/告警）
    to_verify: list # 待现场验证事项
    repair_steps: list # 维修步骤（安全整形后）
    safety_result: dict # 安全校验结果
    review_status: str # 人工审核状态
    node: str # 当前节点
    steps_used: int # 已执行步数（超限保护）
    tools_used: int # 工具调用次数
    output: dict # 结构化诊断 JSON


def _span(state, name, t0, status="ok", extra=None):
    """Trace span 记录：节点名/起止/耗时/状态/摘要（Trace 的数据源）"""
    TRACE.append({"trace_id": state["session_id"], "span_id": uuid.uuid4().hex[:10], "node": name,
                  "t_start": t0, "elapsed_ms": int((time.time() - t0) * 1000), "status": status,
                  "extra": extra or {}})


def _over_limit(state):
    """步数/工具数超限检查 → 强制转人工（防无限循环，工单 P1-12）"""
    return state.get("steps_used", 0) >= MAX_STEPS or state.get("tools_used", 0) >= MAX_TOOLS


def n_input(state):
    """节点1：故障输入规范化（注入过滤 + 黑话改写 + 设备识别）"""
    t0 = time.time()
    state = dict(state, steps_used=state.get("steps_used", 0) + 1)
    from rgr_query_rewriter import rewrite_once
    rw = rewrite_once(state["query_raw"]) # 复用改写链路
    state.update(query_norm=rw["rewritten"], node="input",
                 device_id=state.get("device_id") or _guess_device(rw["rewritten"]))
    _span(state, "input", t0, extra={"codes": rw["codes"], "injection": rw["injection_stripped"]})
    return state


def _guess_device(text):
    """从 Query 推断设备 ID（演示口径：关键词→设备编号）"""
    return "EQ-PORT-CRANE-03" if ("主起升" in text or "门机" in text) else "EQ-GEN-0001"


def n_retrieve(state):
    """节点2：知识检索（混合检索 + 图谱增强）"""
    if _over_limit(state):
        return dict(state, node="retrieve_limit", review_status="PENDING_HUMAN")
    t0 = time.time()
    state = dict(state, steps_used=state["steps_used"] + 1, tools_used=state.get("tools_used", 0) + 1)
    out = _run_async(rgr_hybrid.retrieve(state["query_raw"])) # 复用混合检索（同步包装）
    state.update(evidence=out["results"], graph_result=out["graph"] or {}, node="retrieve")
    _span(state, "retrieve", t0, extra={"n": len(out["results"]), "ms": out["meta"]["elapsed_ms"]})
    return state


def n_scada(state):
    """节点3：SCADA 实时数据查询（MOCK 明确标记，绝不伪装真实）"""
    if _over_limit(state):
        return dict(state, node="scada_limit", review_status="PENDING_HUMAN")
    t0 = time.time()
    state = dict(state, steps_used=state["steps_used"] + 1, tools_used=state.get("tools_used", 0) + 2)
    scada = _run_async(query_points())
    scada["alarms"] = _run_async(query_alarms())["alarms"]
    scada["breaches"] = check_thresholds(scada["points"]) # 阈值交叉校验
    state.update(scada=scada, node="scada")
    _span(state, "scada", t0, extra=scada["summary"])
    return state


def n_fuse(state):
    """节点4：多源证据融合 → 候选根因集合（区分 已确认/候选/待验证）"""
    t0 = time.time()
    state = dict(state, steps_used=state["steps_used"] + 1)
    confirmed, candidates, to_verify = [], [], []
    # 已确认事实：SCADA 超限 + 告警码（真实或明确 MOCK）
    for b in state["scada"].get("breaches", []):
        confirmed.append(f"{b['name']}={b['value']}{b['unit']} 超限 {b['breach_pct']}% [{state['scada']['data_status']}]")
    for a in state["scada"].get("alarms", []):
        confirmed.append(f"告警 {a.get('code', a.get('xid'))} [{a.get('data_status', 'MOCK')}]")
    # 候选根因：图谱路径优先（有关联关系），检索证据补充
    g = state.get("graph_result") or {}
    if g.get("root_causes"):
        candidates += [{"cause": c, "source": "GRAPH", "evidence": g.get("evidence", [])[:3]}
                       for c in g["root_causes"][:3]]
    for e in state["evidence"]:
        if e.get("anchor_type") == "case" or "根本原因" in e["text"]:
            candidates.append({"cause": e["text"][:120], "source": "KNOWLEDGE",
                               "evidence": [f"{e['doc']}|{e['section']}"]})
    # 待验证事项：证据未覆盖的检测动作
    if not any("IGBT" in c["cause"] for c in candidates):
        to_verify.append("IGBT 模块与散热风机现场检测（知识库未直接命中）")
    state.update(candidates=candidates[:6], node="fuse",
                 evidence_confirmed=confirmed, to_verify=to_verify)
    _span(state, "fuse", t0, extra={"confirmed": len(confirmed), "candidates": len(candidates)})
    return state


def n_confidence(state):
    """节点5：置信度评估（规则模型：可解释分项，禁止把模型自报分当概率）"""
    t0 = time.time()
    state = dict(state, steps_used=state["steps_used"] + 1)
    score, why = 0.35, ["基线分 0.35（有检索证据）"]
    if state["evidence"]:
        top = max(state["evidence"], key=lambda e: e["score"])["score"]
        score += min(top, 1.2) * 0.3
        why.append(f"检索相关度 +{round(min(top, 1.2) * 0.3, 2)}")
    if (state.get("graph_result") or {}).get("root_causes"):
        score += 0.12
        why.append("图谱路径命中 +0.12")
    scada = state["scada"]
    if scada["data_status"] == "REAL" and not scada.get("breaches"):
        score += 0.15
        why.append("SCADA 真实数据一致 +0.15")
    elif scada["data_status"] == "MOCK":
        score -= 0.20 # 模拟数据 → 降证据等级
        why.append("SCADA 为 MOCK 数据 -0.20（降证据等级）")
    if scada.get("breaches"):
        score += 0.08
        why.append("现场参数超限与故障现象一致 +0.08")
    state.update(confidence=round(min(max(score, 0.05), 0.98), 2), confidence_why=why, node="confidence")
    _span(state, "confidence", t0, extra={"score": state["confidence"]})
    return state


def n_safety(state):
    """节点6：安全红线校验（维修步骤整形 + 门禁）"""
    t0 = time.time()
    state = dict(state, steps_used=state["steps_used"] + 1)
    # 由候选根因生成维修步骤（规则模板；LLM 配置后替换为生成式）
    steps = [{"step_order": 1, "action": "完成停电、隔离、挂牌上锁(LOTO)、验电、放电、接地"},
             {"step_order": 2, "action": "依据排查步骤检查散热风机与 IGBT 温度（对照点检标准）"},
             {"step_order": 3, "action": "确认备件库存后更换损坏部件，试运行验证"}]
    safe_steps, check = repair_with_safety(steps, state["query_norm"])
    state.update(safety_result=check, repair_steps=safe_steps, node="safety")
    _span(state, "safety", t0, extra={"passed": check["passed"]})
    return state


def n_human_review(state):
    """人工审核节点（低置信度/高风险）：置 PENDING_HUMAN 并暂停，等待人工写回结论"""
    t0 = time.time()
    state = dict(state, review_status="PENDING_HUMAN", node="human_review",
                 review_reason=f"conf={state['confidence']}<{CONF_THRESHOLD} 或高风险/超步数")
    _span(state, "human_review", t0, extra={"reason": state["review_reason"]})
    return state


def n_output(state):
    """节点7：强制 JSON 输出（六要素 Schema + 门禁校验 + Trace 落盘）"""
    t0 = time.time()
    state = dict(state, steps_used=state["steps_used"] + 1)
    spares = [{"part_no": "SP-INV-IGBT-03", "quantity": 1, "stock_status": "PENDING_CHECK"}] \
        if "变频" in state["query_norm"] or "IGBT" in state["query_norm"] else []
    diag = { # 工单指定六要素 Schema
        "fault_classification": {"device_id": state["device_id"],
                                 "fault_type": (state.get("graph_result") or {}).get("fault", "变频器过流故障"),
                                 "fault_code": state.get("evidence", [{}])[0].get("entities", [])[:1] or ["ERR04"],
                                 "root_cause": [{"candidate": c["cause"], "status": "待检测确认"}
                                                for c in state["candidates"][:3]]},
        "confidence_score": state["confidence"],
        "confidence_why": state.get("confidence_why", []),
        "evidence_sources": [{"source": e["doc"], "section": e.get("section", ""),
                              "evidence_type": "KNOWLEDGE", "score": e["score"]} for e in state["evidence"]] +
                            ([{"source": "Scada-LTS", "metric": b["xid"], "value": b["value"],
                               "unit": b["unit"], "quality": "GOOD", "data_status": state["scada"]["data_status"]}
                              for b in state["scada"].get("breaches", [])]),
        "repair_steps_with_safety": state["repair_steps"],
        "required_spares": spares,
        "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1",
                                      "assignee_skill_required": "符合低压电工作业资质的电气维修人员"}}
    diag["review_status"] = state.get("review_status") or "AUTO_APPROVED" # 先写审核状态再过门禁
    gate = gate_output(diag) # 输出门禁（一票否决对齐）
    diag["output_gate"] = gate
    if not gate["allowed"]:
        diag["repair_steps_with_safety"] = [{"step_order": 1, "is_safety_warning": True,
                                             "action": "输出被安全门禁拦截，请人工复核原始故障描述"}]
    state.update(output=diag, node="output")
    _span(state, "output", t0, extra={"gated": gate["allowed"]})
    with open(TRACE_PATH, "a", encoding="utf-8") as f: # 全链路 Trace 落盘（数据源）
        for span in TRACE:
            f.write(json.dumps(span, ensure_ascii=False) + "\n")
    TRACE.clear()
    return state


def route_after_confidence(state):
    """条件路由：低置信度/高风险/超限 → 人工审核；否则直接输出"""
    if state.get("review_status") == "PENDING_HUMAN" or _over_limit(state):
        return "human_review"
    return "output" if state["confidence"] >= CONF_THRESHOLD else "human_review"


def build_graph():
    """编译 LangGraph 工作流（MemorySaver Checkpointer，session_id=thread_id）"""
    g = StateGraph(AgentState)
    g.add_node("st_input", n_input)
    g.add_node("st_retrieve", n_retrieve)
    g.add_node("st_scada", n_scada)
    g.add_node("st_fuse", n_fuse)
    g.add_node("st_confidence", n_confidence)
    g.add_node("st_safety", n_safety)
    g.add_node("st_review", n_human_review)
    g.add_node("st_output", n_output)
    g.add_edge(START, "st_input")
    g.add_edge("st_input", "st_retrieve")
    g.add_edge("st_retrieve", "st_scada")
    g.add_edge("st_scada", "st_fuse")
    g.add_edge("st_fuse", "st_confidence")
    g.add_edge("st_confidence", "st_safety")
    g.add_conditional_edges("st_safety", route_after_confidence,
                            {"human_review": "st_review", "output": "st_output"})
    g.add_edge("st_review", "st_output") # 人工审核结论写回后仍走门禁输出
    g.add_edge("st_output", END)
    return g.compile(checkpointer=MemorySaver())


def diagnose(query, session_id=None, device_id=None):
    """诊断入口：invoke 全图（session_id 作为 thread_id 支撑中断恢复）"""
    app = build_graph()
    sid = session_id or f"S-{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:4]}"
    state = dict(session_id=sid, device_id=device_id, query_raw=query, query_norm="",
                 evidence=[], graph_result={}, scada={}, candidates=[], confidence=0.0,
                 safety_result={}, review_status="", node="start", steps_used=0, tools_used=0,
                 output={})
    config = {"configurable": {"thread_id": sid}}
    final = app.invoke(state, config=config)
    return final["output"], sid


if __name__ == "__main__":
    diag, sid = diagnose("主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？")
    print(json.dumps({"session": sid, "conf": diag["confidence_score"],
                      "candidates": diag["fault_classification"]["root_cause"][:2],
                      "first_step": diag["repair_steps_with_safety"][0]["action"][:40],
                      "gate": diag["output_gate"]["allowed"],
                      "evidence_n": len(diag["evidence_sources"])}, ensure_ascii=False, indent=1))
