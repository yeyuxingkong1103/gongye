"""工单9（05）—— 全链路 Trace 监控与告警。

记录一次故障诊断从输入到工单的完整链路；支持按设备/故障码/工单/Trace ID
查询；对模型超时、工具失败、Trace 中断、低置信度、安全校验失败告警。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional


@dataclass
class TraceRecord:
    """一次请求的监控记录。"""
    trace_id: str
    device_id: str = ""
    fault_code: str = ""
    workorder_id: str = ""
    spans: List[dict] = field(default_factory=list)
    total_duration_ms: float = 0.0
    confidence: float = 0.0
    safety_passed: bool = True
    reranker_status: str = "ok"
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))

    def to_dict(self) -> dict:
        return asdict(self)

    def node_timings(self) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for s in self.spans:
            out[s.get("node", "?")] = round(out.get(s.get("node", "?"), 0.0) + s.get("duration_ms", 0.0), 3)
        return out


@dataclass
class Alert:
    """告警。"""
    level: str          # P0/P1/P2/P3
    type: str
    trace_id: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


class TraceStore:
    """Trace 存储与多维检索。"""

    def __init__(self) -> None:
        self.records: Dict[str, TraceRecord] = {}

    def save(self, trace: dict, device_id: str = "", fault_code: str = "",
             workorder_id: str = "", confidence: float = 0.0,
             safety_passed: bool = True, reranker_status: str = "ok") -> TraceRecord:
        """保存/覆盖一条 Trace（按 trace_id）。"""
        rec = TraceRecord(
            trace_id=trace.get("trace_id", ""), device_id=device_id, fault_code=fault_code,
            workorder_id=workorder_id, spans=trace.get("spans", []),
            total_duration_ms=trace.get("total_duration_ms", 0.0),
            confidence=confidence, safety_passed=safety_passed,
            reranker_status=reranker_status,
        )
        self.records[rec.trace_id] = rec
        return rec

    def get(self, trace_id: str) -> Optional[TraceRecord]:
        return self.records.get(trace_id)

    def query(self, device_id: Optional[str] = None, fault_code: Optional[str] = None,
              workorder_id: Optional[str] = None, trace_id: Optional[str] = None) -> List[TraceRecord]:
        """按设备/故障码/工单/Trace ID 查询。"""
        out = []
        for r in self.records.values():
            if trace_id and r.trace_id != trace_id:
                continue
            if device_id and r.device_id != device_id:
                continue
            if fault_code and r.fault_code != fault_code:
                continue
            if workorder_id and r.workorder_id != workorder_id:
                continue
            out.append(r)
        return out

    def dashboard(self) -> dict:
        """监控面板聚合：请求量、平均耗时、低置信、安全失败、最慢节点。"""
        recs = list(self.records.values())
        n = len(recs) or 1
        node_avg: Dict[str, float] = {}
        for r in recs:
            for node, dur in r.node_timings().items():
                node_avg[node] = node_avg.get(node, 0.0) + dur
        node_avg = {k: round(v / n, 2) for k, v in node_avg.items()}
        return {
            "requests": len(recs),
            "avg_duration_ms": round(sum(r.total_duration_ms for r in recs) / n, 2),
            "low_confidence": sum(1 for r in recs if r.confidence and r.confidence < 0.75),
            "safety_failed": sum(1 for r in recs if not r.safety_passed),
            "degraded": sum(1 for r in recs if r.reranker_status == "fallback"),
            "slowest_node": max(node_avg.items(), key=lambda x: x[1])[0] if node_avg else "",
        }


class AlertEngine:
    """告警引擎。"""

    def __init__(self, slow_node_ms: float = 3000.0) -> None:
        self.slow_node_ms = slow_node_ms

    def check(self, rec: TraceRecord) -> List[Alert]:
        """对单条 Trace 生成告警。"""
        alerts: List[Alert] = []
        for s in rec.spans:
            if s.get("status") == "ERROR":
                alerts.append(Alert("P1", "TOOL_FAILURE", rec.trace_id,
                                    f"节点 {s.get('node')} 执行失败"))
            if s.get("status") == "DEGRADED":
                alerts.append(Alert("P2", "DEGRADED", rec.trace_id,
                                    f"节点 {s.get('node')} 降级"))
            if s.get("duration_ms", 0) > self.slow_node_ms:
                alerts.append(Alert("P2", "SLOW_NODE", rec.trace_id,
                                    f"节点 {s.get('node')} 耗时 {s.get('duration_ms')}ms"))
        if rec.confidence and rec.confidence < 0.75:
            alerts.append(Alert("P2", "LOW_CONFIDENCE", rec.trace_id,
                                f"置信度 {rec.confidence} < 0.75 转人工"))
        if not rec.safety_passed:
            alerts.append(Alert("P0", "SAFETY_VIOLATION", rec.trace_id, "安全校验未通过"))
        if not rec.spans:
            alerts.append(Alert("P1", "TRACE_BROKEN", rec.trace_id, "Trace 中断（无 span）"))
        return alerts
