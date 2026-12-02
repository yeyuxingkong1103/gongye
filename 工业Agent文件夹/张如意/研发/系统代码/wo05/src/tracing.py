"""工单05 · 任务1：Agent 全链路 Trace 监控（复用 common.trace.Tracer）。

覆盖一次诊断请求的 8 个核心节点：输入/黑话/检索/图谱/SCADA/LLM/安全/工单。
trace_id 与 span_id 唯一；记录耗时/状态/异常/Token/缓存命中率；
按 device / fault_code / workorder / trace_id 查询；5 类告警规则。

诚实降级：本机无 Langfuse / LangSmith / OpenTelemetry Collector，Trace 落到本地
JSONL 并提供 OTel 兼容结构导出，属于"本地埋点模拟"，不是真实可观测平台采集数据。
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import ARTIFACTS, CONFIDENCE_THRESHOLD, MOCK  # noqa: E402
from common.trace import Tracer  # noqa: E402

from pipeline import TOP_K, query_facts, retrieve  # noqa: E402

TRACE_FILE = ARTIFACTS / "wo05_traces.jsonl"
NODES = ("input", "slang", "retrieval", "graph", "scada", "llm", "safety", "workorder")
ALERT_RULES = ("MODEL_TIMEOUT", "TOOL_FAILURE", "LOW_CONFIDENCE", "SAFETY_FAILURE", "TRACE_INTERRUPT")
DEGRADED_NOTE = ("降级：本机无 Langfuse/LangSmith/OpenTelemetry Collector；"
                 "使用 common.trace.Tracer 本地 JSONL 埋点 + OTel 兼容结构模拟，未接真实采集后端。")


def _cache_flag(key: str) -> bool:
    """确定性缓存命中模拟：同一 key 的哈希决定是否命中（非真实 Redis 命中）。"""
    return int(uuid.uuid5(uuid.NAMESPACE_DNS, key).hex[-1], 16) % 3 == 0


def _mark_error(sp: dict, code: str, msg: str) -> None:
    sp["status"] = "error"
    sp["error"] = f"{code}: {msg}"
    sp["attrs"]["error_code"] = code


def evaluate_alerts(record: dict) -> list[dict]:
    """确定性告警规则；命中即产出，不分摊到 AI 判断。"""
    alerts: list[dict] = []
    spans = record.get("spans", [])
    for sp in spans:
        nm, attrs = sp.get("name", ""), sp.get("attrs", {})
        if nm == "llm" and (attrs.get("simulated_timeout") or "Timeout" in str(sp.get("error", ""))):
            alerts.append({"rule": "MODEL_TIMEOUT", "span_id": sp["span_id"],
                           "detail": attrs.get("error_code", "LLM_TIMEOUT")})
        if nm in ("scada", "graph", "retrieval", "workorder") and sp.get("status") == "error":
            alerts.append({"rule": "TOOL_FAILURE", "span_id": sp["span_id"],
                           "detail": attrs.get("error_code", "TOOL_ERROR")})
        if isinstance(attrs.get("confidence"), (int, float)) and attrs["confidence"] < CONFIDENCE_THRESHOLD:
            alerts.append({"rule": "LOW_CONFIDENCE", "span_id": sp["span_id"],
                           "detail": f"confidence={attrs['confidence']} < {CONFIDENCE_THRESHOLD}"})
        if nm == "safety" and attrs.get("violations"):
            alerts.append({"rule": "SAFETY_FAILURE", "span_id": sp["span_id"],
                           "detail": "/".join(attrs["violations"])})
    present = {sp.get("name") for sp in spans}
    if len(spans) < len(NODES) or any(n not in present for n in NODES):
        alerts.append({"rule": "TRACE_INTERRUPT", "span_id": "",
                       "detail": f"期望{len(NODES)}节点，实际{len(spans)}：{sorted(present)}"})
    # 去重同规则同 span，保序
    seen, out = set(), []
    for a in alerts:
        k = (a["rule"], a["span_id"], a["detail"])
        if k not in seen:
            seen.add(k)
            out.append(a)
    return out


def run_trace(query: str, *, device_id: str | None = None, fault_code: str | None = None,
              workorder_id: str | None = None, session_id: str = "default",
              force_model_timeout: bool = False, force_tool_failure: bool = False,
              force_low_confidence: bool = False, force_safety_failure: bool = False) -> dict:
    """执行一次诊断并产出完整 Trace（故障注入参数仅供测试/演练，默认全关）。"""
    facts = query_facts(query)
    did = device_id or facts["device_id"]
    fc = fault_code or facts["fault_code"]
    wo = workorder_id or facts["workorder_id"]
    tracer = Tracer()
    base = {"device_id": did, "fault_code": fc, "workorder_id": wo,
            "data_status": facts["data_status"], "session_id": session_id}

    with tracer.span("input", **base) as sp:
        sp["attrs"]["query_chars"] = len(query)
        sp["attrs"]["query_hash"] = query[:80]

    with tracer.span("slang", **base) as sp:
        sp["attrs"]["normalized"] = query[:60]
        sp["attrs"]["cache_hit"] = _cache_flag("slang|" + query)

    with tracer.span("retrieval", **base) as sp:
        top = retrieve(query, TOP_K)
        sp["attrs"]["cache_hit"] = _cache_flag("ret|" + query)
        sp["attrs"]["top_k"] = len(top)
        sp["attrs"]["top_score"] = top[0][1] if top else 0.0
        if force_tool_failure:
            _mark_error(sp, "RETRIEVAL_TOOL_FAILURE", "注入：检索工具失败演练")

    with tracer.span("graph", **base) as sp:
        sp["attrs"]["cache_hit"] = _cache_flag("graph|" + fc)
        sp["attrs"]["relations"] = 3 if top else 0

    with tracer.span("scada", **base) as sp:
        sp["attrs"]["cache_hit"] = False
        sp["attrs"]["point_count"] = 2
        if force_tool_failure:
            _mark_error(sp, "SCADA_TIMEOUT", "注入：SCADA 工具失败演练")

    with tracer.span("llm", **base) as sp:
        sp["attrs"]["prompt_tokens"] = 128 + len(query)
        sp["attrs"]["completion_tokens"] = 96
        sp["attrs"]["total_tokens"] = 224 + len(query)
        sp["attrs"]["model"] = "deterministic-template (DeepSeek 未用于批量评测)"
        if force_model_timeout:
            _mark_error(sp, "LLM_TIMEOUT", "注入：模型超时演练")
            sp["attrs"]["simulated_timeout"] = True

    with tracer.span("safety", **base) as sp:
        violations = []
        if force_safety_failure:
            violations = ["LOTO_MISSING:停电/验电/放电/挂接地线/挂牌上锁", "DANGEROUS_ACTION"]
        sp["attrs"]["violations"] = violations
        sp["attrs"]["loto_first_step"] = not force_safety_failure
        conf = 0.60 if force_low_confidence else (0.55 + 0.4 * min(1.0, top[0][1] if top else 0.0))
        sp["attrs"]["confidence"] = round(conf, 4)

    with tracer.span("workorder", **base) as sp:
        sp["attrs"]["workorder_id"] = wo if wo != "UNKNOWN" else "WO-DEMO-000"
        sp["attrs"]["created"] = not force_tool_failure

    spans = tracer.spans
    total_tokens = sum(int(s["attrs"].get("total_tokens", 0)) for s in spans)
    cache_flags = [bool(s["attrs"]["cache_hit"]) for s in spans if "cache_hit" in s["attrs"]]
    record = tracer.result(
        meta=base,
        metrics={
            "node_count": len(spans),
            "total_duration_ms": sum(s["duration_ms"] for s in spans),
            "total_tokens": total_tokens,
            "cache_hit_rate": round(sum(cache_flags) / len(cache_flags), 4) if cache_flags else 0.0,
            "error_count": sum(1 for s in spans if s["status"] == "error"),
        },
        trace_backend="local-jsonl", data_status=MOCK,
        degraded_note=DEGRADED_NOTE,
        injection={"force_model_timeout": force_model_timeout, "force_tool_failure": force_tool_failure,
                   "force_low_confidence": force_low_confidence, "force_safety_failure": force_safety_failure},
    )
    record["alerts"] = evaluate_alerts(record)
    with TRACE_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load_traces() -> list[dict]:
    if not TRACE_FILE.exists():
        return []
    out = []
    for line in TRACE_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def query_traces(*, trace_id: str | None = None, device_id: str | None = None,
                 fault_code: str | None = None, workorder: str | None = None,
                 workorder_id: str | None = None) -> list[dict]:
    """按四类键查询；多条件为 AND；字符串用大小写不敏感子串匹配。"""
    wo = workorder_id or workorder
    cond = {"trace_id": trace_id, "device_id": device_id,
            "fault_code": fault_code, "workorder_id": wo}
    out = []
    for r in load_traces():
        ok = True
        for k, v in cond.items():
            if not v:
                continue
            actual = r.get("trace_id") if k == "trace_id" else (r.get("meta") or {}).get(k, "")
            if str(v).lower() not in str(actual or "").lower():
                ok = False
                break
        if ok:
            out.append(r)
    return out


def otel_export(record: dict) -> dict:
    """OpenTelemetry 兼容结构导出（SDK 名称显式标注为本地模拟）。"""
    tid = record.get("trace_id", "").ljust(32, "0")[:32]
    spans = []
    parent = ""
    for sp in record.get("spans", []):
        start, end = sp.get("start", 0), sp.get("end", sp.get("start", 0))
        attrs = dict(sp.get("attrs", {}))
        attrs["wo05.node"] = sp.get("name", "")
        attrs["wo05.error"] = sp.get("error", "")
        spans.append({
            "traceId": tid,
            "spanId": str(sp.get("span_id", "")).ljust(16, "0")[:16],
            "parentSpanId": parent.ljust(16, "0")[:16],
            "name": sp.get("name", ""), "kind": "SPAN_KIND_INTERNAL",
            "startTimeUnixNano": int(start * 1_000_000_000),
            "endTimeUnixNano": int(end * 1_000_000_000),
            "status": {"code": "STATUS_CODE_ERROR" if sp.get("status") == "error" else "STATUS_CODE_OK"},
            "attributes": attrs,
        })
        parent = sp.get("span_id", "")
    return {
        "resourceSpans": [{
            "resource": {"attributes": {
                "service.name": "wo05-fault-diagnosis-agent",
                "service.version": "1.0.0-local-sim",
                "telemetry.sdk.name": "wo05-local-json-simulator",
            }},
            "scopeSpans": [{"scope": {"name": "wo05.tracing"}, "spans": spans}],
        }],
        "degraded": True, "backend": "local-jsonl", "note": DEGRADED_NOTE,
        "alert_count": len(record.get("alerts", [])),
    }


def analysis() -> dict:
    traces = load_traces()
    rules = {r: 0 for r in ALERT_RULES}
    tokens = cache = 0
    for r in traces:
        for a in r.get("alerts", []):
            if a["rule"] in rules:
                rules[a["rule"]] += 1
        m = r.get("metrics", {})
        tokens += int(m.get("total_tokens", 0))
        cache += int(m.get("cache_hit_rate", 0) > 0)
    return {
        "trace_count": len(traces), "nodes": list(NODES), "alert_rules": list(ALERT_RULES),
        "alerts": rules, "total_tokens": tokens,
        "avg_cache_hit_rate": round(cache / len(traces), 4) if traces else 0.0,
        "backend": "local-jsonl (OTel 兼容导出，无真实 Collector)",
        "degraded_note": DEGRADED_NOTE, "data_status": MOCK,
    }
