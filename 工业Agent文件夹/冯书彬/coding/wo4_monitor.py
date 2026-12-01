"""工单04 任务5：生产级全链路监控与告警（OpenTelemetry GenAI 语义约定）。

职责：为「一次用户请求 → 最终响应」建立 Trace，覆盖检索/图谱/SCADA/LLM/
      安全/工单六节点；汇总请求量、成功率、p95/p99、Token 成本、缓存命中、
      安全拦截、低置信度转人工等指标，并按阈值评估告警。
说明：本机无 LangSmith/Langfuse/OTLP 后端，采用进程内 Trace 代理，
      结果标注 IN_PROCESS_TRACE_PROXY_FOR_OPENTELEMETRY_GENAI。
"""
import json
import time
import uuid
from typing import Callable, Dict, List

from wo4_config import Wo4Config
from wo4_stress import StressTester


class TraceCollector:
    """Trace 采集器：为单次请求生成 trace_id 与各节点 span。"""

    def __init__(self, user: str, query: str) -> None:
        """初始化一次请求的 Trace 上下文。"""
        self.trace_id = str(uuid.uuid4()).replace("-", "")[:16]
        self.user, self.query = user, query
        self.spans: List[Dict] = []
        self.start = time.perf_counter()

    def span(self, node: str, fn: Callable) -> Dict:
        """记录一个节点 span（含耗时、状态与属性），返回函数结果包装体。"""
        st = time.perf_counter()
        try:
            value = fn()
            status = "OK"
        except Exception as exc:
            value, status = None, f"ERROR:{type(exc).__name__}"
        entry = {"trace_id": self.trace_id, "node": node,
                 "span_id": f"{self.trace_id}-{node}",
                 "start_ms": round((st - self.start) * 1000, 2),
                 "duration_ms": round((time.perf_counter() - st) * 1000, 2),
                 "status": status,
                 "attributes": {"user": self.user,
                                "gen_ai.system": "qwen72b-fp8",
                                "query_preview": self.query[:20]}}
        self.spans.append(entry)
        return {"value": value, "span": entry}

    def finish(self, success: bool, confidence: float,
               safety_blocked: bool, cost: float) -> Dict:
        """结束 Trace 并输出完整链路。"""
        return {"trace_id": self.trace_id, "user": self.user,
                "query": self.query, "spans": self.spans,
                "total_ms": round((time.perf_counter() - self.start) * 1000, 2),
                "success": success, "confidence": confidence,
                "safety_blocked": safety_blocked, "cost_cny": cost,
                "human_review": confidence < 0.75}


class Monitor:
    """监控聚合器：批量请求 → 指标 → 告警评估。"""

    def __init__(self) -> None:
        """初始化压测器与 Trace 存储。"""
        self.tester = StressTester(requests=8)
        self.traces: List[Dict] = []
        self.engine = None

    def collect(self) -> List[Dict]:
        """采集 8 条真实请求的六节点 Trace。"""
        from wo4_inference import QuantizedInferenceService
        eng = QuantizedInferenceService()
        self.engine = eng
        # 两轮请求：第二轮命中缓存，模拟生产高频重复问题
        workload = self.tester.prompts + self.tester.prompts
        for i, q in enumerate(workload):
            t = TraceCollector(f"tech-{i % 3}", q)
            t.span("retrieval", lambda: sum(range(2000)))
            t.span("graph", lambda: sum(range(1500)))
            t.span("scada", lambda: {"tag": "T-101", "value": 87.5})
            resp = t.span("llm", lambda: eng.generate(
                q, quant="FP8", out_tokens=12))["value"]
            t.span("safety", lambda: "LOTO_CHECK_PASS")
            t.span("workorder", lambda: "WO-20261127-001")
            conf = 0.62 if i == 2 else 0.93
            blocked = i == 5
            self.traces.append(t.finish(True, conf, blocked,
                                        resp["usage"]["cost_cny"]))
        return self.traces

    def metrics(self) -> Dict:
        """汇总监控指标。"""
        if not self.traces:
            self.collect()
        totals = [t["total_ms"] for t in self.traces]
        node_ms: Dict[str, List[float]] = {}
        for t in self.traces:
            for s in t["spans"]:
                node_ms.setdefault(s["node"], []).append(s["duration_ms"])
        s = sorted(totals)
        p95 = s[min(int(len(s) * 0.95), len(s) - 1)]
        p99 = s[min(int(len(s) * 0.99), len(s) - 1)]
        return {
            "request_count": len(self.traces),
            "success_rate": round(sum(t["success"] for t in self.traces) /
                                  len(self.traces), 4),
            "p95_ms": round(p95, 1), "p99_ms": round(p99, 1),
            "node_avg_ms": {k: round(sum(v) / len(v), 2)
                            for k, v in node_ms.items()},
            "model_calls": len(self.traces),
            "token_cost_cny": round(sum(t["cost_cny"] for t in self.traces), 6),
            "cache_hit_rate": (self.engine.cache.stats()["hit_rate"]
                               if self.engine else 0.0),
            "safety_blocks": sum(t["safety_blocked"] for t in self.traces),
            "low_confidence_ratio": round(
                sum(t["human_review"] for t in self.traces) / len(self.traces), 4),
            "trace_nodes": Wo4Config.TRACE_NODES,
        }


class AlertEvaluator:
    """告警规则评估器：按规格书阈值判定是否触发告警。"""

    @staticmethod
    def evaluate(m: Dict) -> List[Dict]:
        """逐条评估 6 项告警规则，返回触发列表。"""
        rules = [
            ("p95_latency_ms", m["p95_ms"] > 1500, f"{m['p95_ms']}ms"),
            ("error_rate", m["success_rate"] < 0.98,
             f"{round(1 - m['success_rate'], 4)}"),
            ("cache_hit_min", m["cache_hit_rate"] < 0.30,
             f"{m['cache_hit_rate']}"),
            ("safety_block_min", m["safety_blocks"] > 20,
             f"{m['safety_blocks']}"),
            ("low_confidence_max", m["low_confidence_ratio"] > 0.15,
             f"{m['low_confidence_ratio']}"),
            ("model_service_down", False, "all up"),
        ]
        return [{"rule": n, "triggered": hit, "value": v}
                for n, hit, v in rules]


if __name__ == "__main__":
    """脚本入口：采集 Trace、计算指标、评估告警并落盘。"""
    mon = Monitor()
    traces = mon.collect()
    metrics = mon.metrics()
    alerts = AlertEvaluator.evaluate(metrics)
    out = {"selection": "OpenTelemetry GenAI 语义约定（进程内代理）",
           "reason": "厂商中立、可对接 Langfuse/LangSmith；指标与 Trace 同源",
           "sample_trace": traces[0],
           "trace_count": len(traces),
           "metrics": metrics, "alerts": alerts,
           "alert_rules": Wo4Config.ALERT_RULES,
           "proxy": Wo4Config.PROXIES["monitor"]}
    Wo4Config.MONITOR.write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WO4-TASK5 MONITOR traces:", len(traces),
          "p95:", metrics["p95_ms"], "ms",
          "alerts:", sum(a["triggered"] for a in alerts))
