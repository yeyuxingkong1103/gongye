# -*- coding: utf-8 -*-
"""Agent 全链路 Trace 查询与告警（OpenTelemetry 兼容结构）

Trace 数据源：落盘的 agent_trace.jsonl（trace_id/span_id/node/耗时/状态/摘要）。
不重复造监控平台——按 OTel GenAI 语义约定组织 span，提供：
  按设备编号/故障码/工单ID/Trace ID 查询完整链路；成本指标聚合；五类异常告警检测。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import PROJECT_ROOT

TRACE_PATH = os.path.join(PROJECT_ROOT, "研发", "data", "agent_trace.jsonl")
SCADA_LOG = os.path.join(PROJECT_ROOT, "研发", "data", "scada_calls.jsonl")
ERP_LOG = os.path.join(PROJECT_ROOT, "研发", "data", "erp_eam_calls.jsonl")
WO_LOG = os.path.join(os.path.dirname(TRACE_PATH), "wo_logs.jsonl")

# 告警规则：模型超时 / 工具失败 / Trace中断 / 低置信度 / 安全校验失败
ALERT_RULES = {
    "MODEL_TIMEOUT": lambda spans: any(s["node"] == "retrieve" and s["elapsed_ms"] > 8000 for s in spans),
    "TOOL_FAILURE": lambda spans: any(s.get("status") not in (None, "ok") for s in spans),
    "TRACE_INTERRUPT": lambda spans: [s["node"] for s in spans] and "output" not in [s["node"] for s in spans],
    "LOW_CONFIDENCE": lambda spans: any(s["node"] == "human_review" for s in spans),
    "SAFETY_FAIL": lambda spans: any("SAFETY" in json.dumps(s.get("extra", {})) for s in spans),
}


def load_traces():
    """读全部 trace（每行一个 span；OTel span 结构：trace/span/parent/name/time/status）"""
    if not os.path.exists(TRACE_PATH):
        return []
    return [json.loads(l) for l in open(TRACE_PATH, encoding="utf-8")]


def get_trace(trace_id):
    """按 Trace ID 取完整链路（span 树 + 各节点耗时/状态）"""
    spans = [s for s in load_traces() if s["trace_id"] == trace_id]
    return {"trace_id": trace_id, "span_count": len(spans),
            "nodes": [{"span_id": s["span_id"], "name": s["node"], "ms": s["elapsed_ms"],
                       "status": s.get("status"), "extra": s.get("extra", {})} for s in spans],
            "total_ms": sum(s["elapsed_ms"] for s in spans),
            "alerts": [k for k, rule in ALERT_RULES.items() if rule(spans)]}


def search(device_id=None, fault_code=None, workorder_id=None, trace_id=None):
    """多维查询（设备编号/故障码/工单ID/Trace ID）→ 命中的 trace 列表"""
    traces = load_traces()
    out, seen = [], set()
    for s in traces:
        blob = json.dumps(s, ensure_ascii=False)
        hit = ((trace_id and s["trace_id"] == trace_id)
               or (device_id and device_id in blob)
               or (fault_code and fault_code.upper() in blob.upper())
               or (workorder_id and workorder_id in blob))
        if hit and s["trace_id"] not in seen:
            seen.add(s["trace_id"])
            out.append(get_trace(s["trace_id"]))
    return out


def cost_report():
    """成本指标聚合：Token 消耗估算 / 缓存命中 / 工具调用耗时分布"""
    spans = load_traces()
    emb_tokens = sum((s.get("extra") or {}).get("n", 0) for s in spans if s["node"] == "retrieve")
    tool_calls = [s for s in spans if s["node"] in ("scada",)]
    return {"traces": len({s["trace_id"] for s in spans}), "spans": len(spans),
            "emb_tokens_est": emb_tokens,
            "tool_calls": len(tool_calls),
            "tool_p95_ms": sorted(s["elapsed_ms"] for s in tool_calls)[int(len(tool_calls) * 0.95) - 1] if tool_calls else None,
            "human_review_rate": round(100 * sum(1 for s in spans if s["node"] == "human_review")
                                       / max(len({s["trace_id"] for s in spans}), 1), 1)}


if __name__ == "__main__":
    # 冒烟：最近一条 trace 的完整链路 + 告警 + 成本报表
    traces = load_traces()
    if traces:
        tid = traces[-1]["trace_id"]
        t = get_trace(tid)
        print(f"Trace {tid}: {t['span_count']} spans, {t['total_ms']}ms, alerts={t['alerts']}")
        for n in t["nodes"]:
            print(f" {n['name']:14s} {n['ms']:>6}ms {n['status'] or ''}")
    print("成本报表:", json.dumps(cost_report(), ensure_ascii=False))
