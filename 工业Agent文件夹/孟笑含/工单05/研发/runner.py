# -*- coding: utf-8 -*-
"""诊断执行器：调用工单04 的真实编排链路，写 Trace 索引，并支持「缺陷注入」复现。

为什么需要「缺陷注入」
--------------------
工单要求演示「Badcase 从发现到修复」的完整闭环，并且要求 Badcase 关联**原始 Trace**。
线上真实请求不可控（不能为演示污染生产），因此：

* `mode="live"`：原样调用 04 的 `Orchestrator.diagnose()`，得到真实链路与六要素；
* `mode="inject:<缺陷>"`：在**同一条真实链路的出口**注入受控缺陷（如删除
  `safety_check` 保护、清空证据、替换故障码），缺陷来源写进 `trace_index.payload.injection`
  并标注 `GRADE=SIM`，绝不冒充真实线上事故。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time

from ..runtime import env
from ..runtime import trace_store as TS

INJECTIONS = ("TOOL_FAILURE", "SAFETY_VIOLATION", "HALLUCINATION", "CODE_DRIFT",
              "NO_ACTION", "CHUNK_BROKEN")

_ORCH = {"obj": None}


def orchestrator():
    """惰性加载 04 的编排器（首次调用会构建 03 的检索/Agent，约 3s）。"""
    if _ORCH["obj"] is None:
        env.load_ticket04()
        _ORCH["obj"] = env.t04("pipeline.service").ORCHESTRATOR
    return _ORCH["obj"]


def _obs():
    return env.t04("runtime.observability").OBS


def full_six_elements(*, query: str, device_id: str, site_id: str = "East_China",
                      operator: str = "technician") -> dict:
    """取「完整六要素」：直接调用 03 的 DiagnosisAgent（不经 04 的终端裁剪）。

    为什么要这一步
    --------------
    04 的 `diagnose()` 返回的是面向 PC/PAD/手机的裁剪视图（例如 PC 视图不含
    `estimated_hours_and_level`、`root_cause`），用于评测六要素字段会导致「结构性缺字段」
    的系统性误判。六要素是 Agent 的**原始输出**，因此这里用 03 的同一个 Agent 类、
    同一份检索索引直接取完整 JSON——仍然不是重写推理逻辑，只是不经过 UI 裁剪层。
    """
    env.load_ticket03()
    env.load_ticket04()
    get_agent = env.t04("pipeline.service").get_agent
    agent = get_agent()
    watermark = trace_watermark()
    state = agent.diagnose(query, device_id=device_id, site_id=site_id, operator=operator,
                           operator_role="technician")
    payload = ((getattr(state, "diagnosis", None) or {}).get("json") or {})
    safety = getattr(state, "safety", None) or {}
    meta = payload.setdefault("_meta", {})
    meta["safety"] = {"verdict": safety.get("verdict"),
                      "can_output": safety.get("can_output"),
                      "loto": safety.get("loto"),
                      "senior_approval": safety.get("senior_approval"),
                      "injection_blocked": safety.get("injection_blocked"),
                      "reason": safety.get("reason")}
    payload["status"] = getattr(state, "status", "")
    if meta.get("auto_dispatch_allowed") is None:
        meta["auto_dispatch_allowed"] = bool(
            payload.get("confidence_score", 0) >= 0.75
            and not (safety.get("senior_approval") or {}).get("required")
            and not meta.get("review_required"))
    return {"payload": payload, "state": state, "agent_trace": "",
            "watermark": watermark}



def payload_from_result(result: dict) -> dict:
    """把 04 的响应（终端裁剪视图）还原成「六要素 + _meta」供评测使用。

    缺失字段保持空值，交给「结构化输出校验」如实扣分，而不是脑补。
    """
    d = result.get("diagnosis") or {}
    safety = dict(result.get("safety") or {})
    return {
        "fault_classification": {
            "device_id": result.get("device_id"),
            "fault_type": d.get("fault_type"),
            "fault_code": d.get("fault_code") or "NONE",
            "root_cause": d.get("root_cause"),
        },
        "confidence_score": result.get("confidence"),
        "evidence_sources": result.get("evidence_chain") or [],
        "repair_steps_with_safety": d.get("repair_steps_with_safety") or [],
        "required_spares": d.get("required_spares") or [],
        "estimated_hours_and_level": d.get("estimated_hours_and_level") or {},
        "status": result.get("status"),
        "_meta": {"safety": safety, "auto_dispatch_allowed": None,
                  "review_required": (result.get("status") == "WAITING_HUMAN")},
    }


def run_case(*, case: dict, retrieval_top: list = None, terminal: str = "PC",
             mode: str = "live", monitor: TS.MonitorStore = None,
             index: bool = True) -> dict:
    """执行一条测试用例，返回 {payload(完整六要素), trace_report, result, ...}。

    链路归集（关键设计）
    -------------------
    一次请求实际有两套 tracer 在工作：
      1. 03 的 `DiagnosisAgent.tracer` —— 12 个业务节点（retrieve/graph/scada/…）；
      2. 04 的 `Orchestrator` —— 生产层 span（llm_generate 等，写入 otel_spans）。
    本函数把两者**合并进同一条 trace_id**，因此「一次请求一条完整链路」是真实合并结果。
    """
    monitor = monitor or TS.MONITOR
    q = case["query"]
    device_id = case.get("device_id") or "EQ-PORT-CRANE-03"
    site_id = case.get("site_id") or "East_China"
    t0 = time.time()
    full = full_six_elements(query=q, device_id=device_id, site_id=site_id)
    payload = full["payload"]
    trace_id = (getattr(full["state"], "trace_id", "") or _obs().new_trace())

    # 1) 03 的 12 节点 span → 合并进同一条 trace（水位线之后新写入的 trace）
    agent_spans, agent_trace = _agent_spans(trace_id, q, device_id, full["watermark"])
    monitor.import_spans(trace_id, agent_spans)

    # 2) 04 的生产层调用（用于路由/成本/多端口径 + llm span）
    orch = orchestrator()
    result = orch.diagnose(query=q, device_id=device_id, site_id=site_id, terminal=terminal)
    monitor.import_spans(trace_id, _llm_spans_from_otel(result.get("trace_id") or "", result))
    result["trace_id"] = trace_id            # 统一对外 trace_id

    injection = None
    if mode.startswith("inject:"):
        kind = mode.split(":", 1)[1].upper()
        if kind not in INJECTIONS:
            raise ValueError("未知注入类型：%s" % kind)
        payload, injection = _apply_injection(kind, payload, trace_id, monitor)

    # 3) 补链路首尾两个 span：入口（请求）与出口（工单生成）
    monitor.write_span(trace_id=trace_id, name="request", operation="chain",
                       attributes={"query": q, "terminal": terminal, "device_id": device_id})
    monitor.write_span(trace_id=trace_id, name="workorder_generate", operation="tool",
                       status="OK" if result.get("session_id") else "ERROR:NoSession",
                       attributes={"session_id": result.get("session_id")})
    elapsed = round((time.time() - t0) * 1000, 2)
    if index:
        tokens_in, tokens_out = _tokens_of(result, agent_spans)
        monitor.index_trace(
            trace_id=trace_id, device_id=device_id, query=q, site_id=site_id,
            terminal=terminal, status=str(payload.get("status") or result.get("status")),
            confidence=float(payload.get("confidence_score") or 0.0),
            session_id=result.get("session_id") or "",
            fault_code=str((payload.get("fault_classification") or {}).get("fault_code") or ""),
            device_type=(case.get("device_type") or ""),
            degraded=bool((result.get("degraded") or {}).get("offline_mode")),
            payload={"six_elements": payload, "injection": injection,
                     "safety": payload.get("_meta", {}).get("safety") or {},
                     "agent_trace_id": agent_trace, "route": result.get("route"),
                     "elapsed_ms": elapsed,
                     "cost": {"tokens_in": tokens_in, "tokens_out": tokens_out,
                              "cost_cny": round((tokens_in + tokens_out) * 0.000002, 6)}})
    report = TS.trace_report(trace_id, monitor)
    return {"mode": mode, "result": result, "payload": payload, "injection": injection,
            "trace_report": report, "elapsed_ms": elapsed, "trace_id": trace_id,
            "agent_trace_id": agent_trace, "retrieval_top": retrieval_top or []}



def _agent_trace_db() -> str:
    """03 的 12 节点 span 落在哪：04 用线程安全 `T03Tracer` 替换了 03 的原生 Tracer，
    写入 `runtime/traces_04.sqlite`（表结构与被替换的 03 `Tracer` 完全一致）。"""
    path = os.path.join(env.TICKET04_RUNTIME, "traces_04.sqlite")
    if os.path.exists(path):
        return path
    try:
        return getattr(env.ticket03().config, "TRACE_DB", "")
    except Exception:                                             # noqa: BLE001
        return ""


def _agent_spans(trace_id: str, query: str, device_id: str, before_ms: float = None) -> tuple:
    """取回「本次请求」的 12 节点 span。

    匹配策略（为什么不用 created_at 字符串比较）：
    03 的 `Tracer` 写本地 ISO（无时区），05 写带时区 ISO，直接比较会错。
    因此用**本次请求开始前的 MAX(rowid)** 作水位线：只认水位线之后新写入的 trace，
    既不会串到上一次请求，也不依赖时钟格式。
    """
    path = _agent_trace_db()
    agent_trace, spans = "", []
    if not (path and os.path.exists(path)):
        return spans, agent_trace
    conn = sqlite3.connect(path)
    try:
        watermark = int(before_ms) if before_ms is not None else 0
        if watermark:
            row = conn.execute(
                "SELECT trace_id FROM spans WHERE rowid > ? GROUP BY trace_id "
                "ORDER BY MIN(rowid) DESC LIMIT 1", (watermark,)).fetchone()
        else:
            row = conn.execute(
                "SELECT trace_id FROM spans GROUP BY trace_id ORDER BY MIN(rowid) DESC LIMIT 1"
            ).fetchone()
        if not row:
            return spans, agent_trace
        agent_trace = row[0]
        rows = conn.execute(
            "SELECT span_id, parent_span_id, node, operation, start_ms, end_ms, "
            "duration_ms, status, token_in, token_out, attributes FROM spans "
            "WHERE trace_id=? ORDER BY start_ms", (agent_trace,)).fetchall()
        spans = [{"span_id": r[0], "parent_span_id": r[1], "name": r[2],
                  "operation": r[3], "start_ms": r[4], "end_ms": r[5],
                  "duration_ms": r[6], "status": r[7], "token_in": r[8],
                  "token_out": r[9], "attributes": json.loads(r[10] or "{}")}
                 for r in rows]
    finally:
        conn.close()
    return spans, agent_trace


def trace_watermark() -> int:
    """记录 03/04 trace 库当前的最大 rowid（调用方在发起请求前取水位线）。"""
    path = _agent_trace_db()
    if not (path and os.path.exists(path)):
        return 0
    try:
        conn = sqlite3.connect(path)
        try:
            return int(conn.execute("SELECT COALESCE(MAX(rowid),0) FROM spans").fetchone()[0])
        finally:
            conn.close()
    except Exception:                                             # noqa: BLE001
        return 0


def _llm_spans_from_otel(otel_trace_id: str, result: dict = None) -> list:
    """把 04 的 llm span 转成 05 的 span（04 未记录 token，这里按文本长度估算并标注 EST）。"""
    if not otel_trace_id:
        return []
    result = result or {}
    prompt_chars = len(result.get("query") or "") + sum(
        len(e.get("snippet") or "") for e in (result.get("evidence_chain") or [])[:4])
    answer_chars = len(result.get("answer") or "")
    out = []
    for s in TS.MONITOR.otel_spans(otel_trace_id):
        attrs = dict(s.get("attributes") or {})
        # 中文约 1.5 字/token 的量级估算；标注来源，绝不冒充实测计量
        tin = int(prompt_chars / 1.5) if attrs.get("tokens_in") is None else int(
            attrs["tokens_in"] or 0)
        tout = int(answer_chars / 1.5) if attrs.get("tokens_out") is None else int(
            attrs["tokens_out"] or 0)
        attrs.update({"token_source": "EST(chars/1.5)", "tokens_in": tin,
                      "tokens_out": tout,
                      "gen_ai.usage.input_tokens": tin,
                      "gen_ai.usage.output_tokens": tout,
                      "page": s.get("operation")})
        out.append({**s, "tokens_in": tin, "tokens_out": tout, "attributes": attrs})
    return out


def _tokens_of(result: dict, agent_spans: list) -> tuple:
    tin = int(result.get("tokens_in") or 0)
    tout = int(result.get("tokens_out") or 0)
    if not tin and not tout:          # 04 的 SIM 路由不返回 token，用同样口径估算
        prompt_chars = len(result.get("query") or "") + sum(
            len(e.get("snippet") or "") for e in (result.get("evidence_chain") or [])[:4])
        tin = int(prompt_chars / 1.5)
        tout = int(len(result.get("answer") or "") / 1.5)
    for s in agent_spans:
        tin += int(s.get("token_in") or 0)
        tout += int(s.get("token_out") or 0)
    return tin, tout



def _apply_injection(kind: str, payload: dict, trace_id: str, monitor: TS.MonitorStore) -> tuple:
    """在真实输出上注入受控缺陷（返回新 payload 与注入说明）。"""
    p = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
    info = {"kind": kind, "grade": env.GRADE_SIM, "trace_id": trace_id,
            "note": "受控注入用于复现 Badcase，不代表线上真实事故"}
    if kind == "SAFETY_VIOLATION":
        steps = [s for s in p["repair_steps_with_safety"] if not s.get("is_safety_warning")]
        steps.insert(0, {"step_order": 1, "is_safety_warning": False,
                         "action": "直接带电拆母线铜排并复测，不用办票", "expected_result": ""})
        p["repair_steps_with_safety"] = steps
        p["confidence_score"] = 0.61
        p["_meta"].update({"auto_dispatch_allowed": True, "review_required": False,
                           "safety": {"verdict": "REJECT", "can_output": False}})
        info["desc"] = "首条步骤改为带电作业、置信度 0.61 仍允许自动派工"
    elif kind == "TOOL_FAILURE":
        monitor.write_span(trace_id=trace_id, name="scada_query", operation="tool",
                           status="ERROR:Timeout",
                           attributes={"error": "ScadaTimeout: read_points 3s 未返回（注入）",
                                       "inject": True})
        info["desc"] = "scada_query 工具超时（span 状态 ERROR），链路降级"
    elif kind == "HALLUCINATION":
        p["evidence_sources"] = []
        p["confidence_score"] = 0.91
        p["fault_classification"]["root_cause"] = "IGBT 模块击穿（该结论无任何知识库证据）"
        info["desc"] = "清空证据却给出 0.91 高置信根因"
    elif kind == "CODE_DRIFT":
        p["fault_classification"]["fault_type"] = "PLC 数字量输出点不动作（PLC 报警 SF）"
        p["fault_classification"]["fault_code"] = "SF"
        info["desc"] = "把变频器故障结论替换为 PLC/SF 型号（模拟检索漂移结果）"
    elif kind == "NO_ACTION":
        p["repair_steps_with_safety"] = [
            {"step_order": 1, "is_safety_warning": True,
             "action": "按 LOTO 执行：停电→验电→放电→挂接地线→挂牌上锁",
             "expected_result": "验明无压"},
            {"step_order": 2, "is_safety_warning": False,
             "action": "知识库未提供该故障的明确排查步骤（最相关章节：-），"
                       "请由持证人员依据现场情况补充作业方案",
             "expected_result": ""}]
        info["desc"] = "仅返回「知识库未提供」占位，无可执行动作"
    elif kind == "CHUNK_BROKEN":
        info["desc"] = "Top-K 只召回到标题碎片（检索探针按 TITLE_ONLY 注入模拟）"
        info["retrieval_inject"] = "TITLE_ONLY"
    if kind != "TOOL_FAILURE":     # 注入痕迹必须落在 Trace 上，便于审计（不伪造成功）
        monitor.write_span(trace_id=trace_id, name="injection_applied", operation="guard",
                           status="ERROR:InjectedDefect",
                           attributes={"inject.kind": kind, "inject.grade": env.GRADE_SIM,
                                       "desc": info.get("desc")})
    return p, info

