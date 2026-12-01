"""工单05 任务1.1：Trace 四维查询、监控指标聚合与告警汇总。

职责：演示按设备编号/故障码/工单ID/Trace ID 查询完整执行链路；
      聚合请求量、成功率、耗时分位数、Token 成本、缓存命中率、
      工具调用成功率与五类告警，输出监控面板所需数据。
"""
import json
from typing import Dict, List, Optional

from wo5_config import Wo5Config
from wo5_trace import TraceRunner


class TraceQuery:
    """四维查询器：设备编号 / 故障码 / 工单ID / Trace ID。"""

    def __init__(self, traces: List[Dict]) -> None:
        """持有一组 Trace 记录。"""
        self.traces = traces

    def _filter(self, fn) -> List[Dict]:
        """按谓词过滤并返回完整链路摘要。"""
        return [{"trace_id": t["trace_id"], "question": t["question"],
                 "nodes": [{"node": s["node_name"],
                            "duration_ms": s["duration_ms"],
                            "status": s["status"]} for s in t["spans"]],
                 "alerts": t["alerts"], "total_ms": t["total_ms"]}
                for t in self.traces if fn(t)]

    def by_device(self, device_model: str) -> List[Dict]:
        """按设备编号查询。"""
        return self._filter(lambda t: t["device_model"] == device_model)

    def by_fault_code(self, fault_code: str) -> List[Dict]:
        """按故障码查询（子串匹配）。"""
        return self._filter(lambda t: fault_code in t["fault_code"])

    def by_workorder(self, workorder_id: str) -> List[Dict]:
        """按工单 ID 查询。"""
        return self._filter(lambda t: t["workorder_id"] == workorder_id)

    def by_trace(self, trace_id: str) -> Optional[Dict]:
        """按 Trace ID 精确查询。"""
        for t in self.traces:
            if t["trace_id"] == trace_id:
                return t
        return None


class MonitorAggregator:
    """监控指标聚合器：输出面板所需全部指标。"""

    def __init__(self, traces: List[Dict]) -> None:
        """加载 Trace 集合。"""
        self.traces = traces

    def metrics(self) -> Dict:
        """聚合请求量/成功率/耗时/Token/缓存/工具调用。"""
        totals = [t["total_ms"] for t in self.traces]
        s = sorted(totals)
        p95 = s[min(int(len(s) * 0.95), len(s) - 1)]
        tools = sum(t["cost"]["tool_calls"] for t in self.traces)
        fails = sum(t["cost"]["tool_fails"] for t in self.traces)
        return {
            "request_count": len(self.traces),
            "success_rate": round(sum(t["success"] for t in self.traces) /
                                  len(self.traces), 4),
            "p50_ms": round(s[len(s) // 2], 1),
            "p95_ms": round(p95, 1),
            "token_in": sum(t["cost"]["token_in"] for t in self.traces),
            "token_out": sum(t["cost"]["token_out"] for t in self.traces),
            "cache_hit_rate": round(sum(t["cost"]["cache_hit_rate"]
                                        for t in self.traces) /
                                    len(self.traces), 4),
            "tool_calls": tools,
            "tool_success_rate": round((tools - fails) / max(1, tools), 4),
            "trace_nodes": [n for n, _, _ in Wo5Config.TRACE_NODES],
            "proxy": Wo5Config.PROXIES["trace"],
        }

    def alerts(self) -> Dict:
        """按告警类型汇总触发次数与涉及 Trace。"""
        out: Dict[str, List[str]] = {}
        for t in self.traces:
            for a in t["alerts"]:
                out.setdefault(a, []).append(t["trace_id"])
        return {a: {"count": len(ids), "trace_ids": ids}
                for a, ids in sorted(out.items())}


class DemoTraceFactory:
    """演示场景工厂：重建六场景 Trace（TC01~TC05 复用）。"""

    @staticmethod
    def build() -> List[Dict]:
        """回放全部演示场景（正常/漂移/工具失败/无证据/安全/超时）。"""
        runner = TraceRunner()
        return [runner.replay_full(), runner.replay_drift(),
                runner.replay_tool_fail(), runner.replay_no_evidence(),
                runner.replay_safety(), runner.replay_timeout()]


if __name__ == "__main__":
    """脚本入口：回放 Trace → 四维查询 → 指标聚合 → 落盘。"""
    traces = DemoTraceFactory.build()
    Wo5Config.TRACE_STORE.write_text(
        json.dumps({"traces": traces, "proxy": Wo5Config.PROXIES["trace"]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    q = TraceQuery(traces)
    agg = MonitorAggregator(traces)
    demo = {
        "query_by_device": q.by_device("港口门机MQ4043"),
        "query_by_fault_code": q.by_fault_code("ERR04"),
        "query_by_workorder": q.by_workorder("WO-20261127-001"),
        "query_by_trace": q.by_trace(traces[0]["trace_id"]),
        "metrics": agg.metrics(),
        "alerts": agg.alerts(),
        "alert_types_expected": Wo5Config.ALERTS,
        "proxy": Wo5Config.PROXIES["monitor"],
    }
    Wo5Config.TRACE_QUERIES.write_text(
        json.dumps(demo, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WO5 MONITOR requests:", agg.metrics()["request_count"],
          "tool_success:", agg.metrics()["tool_success_rate"],
          "alerts:", list(agg.alerts()))
