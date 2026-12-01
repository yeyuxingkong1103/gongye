# -*- coding: utf-8 -*-
"""
全链路 Trace 与监控埋点（对应工单 03-3 任务 6 / 工单 05 任务 1）
------------------------------------------------------------------
- 每次请求生成唯一 trace_id，每个节点生成 span_id，采用 OpenTelemetry 兼容字段
  （trace_id / span_id / parent_span_id / name / start_time / end_time / status / attributes）。
- 覆盖节点：输入→改写→检索→图谱→SCADA→证据融合→推理→安全校验→置信度→工单。
- Trace 与业务对象（设备编号、故障码、工单号）关联，支持反查；异常自动生成告警事件。
"""
from __future__ import annotations

import contextlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional

from app.core.config import get_settings
from app.core.storage import JsonDocumentStore, JsonLite


def _new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:16]}"


@dataclass
class Span:
    """OpenTelemetry 风格 Span。"""

    name: str
    span_id: str = field(default_factory=lambda: _new_id("sp-"))
    trace_id: str = ""
    parent_span_id: Optional[str] = None
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    status: str = "OK"
    attributes: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def duration_ms(self) -> float:
        return round(((self.end_time or time.time()) - self.start_time) * 1000, 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name, "span_id": self.span_id, "trace_id": self.trace_id,
            "parent_span_id": self.parent_span_id,
            "start_time": round(self.start_time, 3), "end_time": round(self.end_time or 0, 3),
            "duration_ms": self.duration_ms, "status": self.status,
            "attributes": self.attributes, "error": self.error,
        }


class TraceContext:
    """单次请求的 Trace 上下文，负责 Span 生命周期与告警判定。"""

    def __init__(self, trace_id: str, question: str, device_id: str = "",
                 fault_code: str = "", workorder_id: str = "") -> None:
        self.trace_id = trace_id
        self.question = question
        self.device_id = device_id
        self.fault_code = fault_code
        self.workorder_id = workorder_id
        self.spans: List[Span] = []
        self.started_at = time.time()
        self.alerts: List[Dict[str, Any]] = []
        self._stack: List[str] = []

    @contextlib.contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[Span]:
        parent = self._stack[-1] if self._stack else None
        span = Span(name=name, trace_id=self.trace_id, parent_span_id=parent, attributes=attributes)
        self.spans.append(span)
        self._stack.append(span.span_id)
        try:
            yield span
        except Exception as exc:  # noqa: BLE001 - 记录异常并继续向上抛
            span.status = "ERROR"
            span.error = f"{type(exc).__name__}: {exc}"
            self.alerts.append({"type": "SPAN_ERROR", "span": name, "error": span.error,
                                "severity": "P1"})
            raise
        finally:
            span.end_time = time.time()
            self._stack.pop()

    def add_alert(self, alert_type: str, severity: str, message: str) -> None:
        self.alerts.append({"type": alert_type, "severity": severity, "message": message,
                            "trace_id": self.trace_id,
                            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")})

    def summary(self) -> Dict[str, Any]:
        total = round((time.time() - self.started_at) * 1000, 1)
        slowest = max(self.spans, key=lambda s: s.duration_ms, default=None)
        return {
            "trace_id": self.trace_id, "question": self.question,
            "device_id": self.device_id, "fault_code": self.fault_code,
            "workorder_id": self.workorder_id, "total_ms": total,
            "span_count": len(self.spans),
            "slowest_span": {"name": slowest.name, "ms": slowest.duration_ms} if slowest else None,
            "alerts": self.alerts,
            "status": "ERROR" if any(s.status == "ERROR" for s in self.spans) else "OK",
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.started_at)),
            "spans": [s.to_dict() for s in self.spans],
        }


class TraceStore:
    """Trace 持久化与检索：按 trace_id / 设备 / 故障码 / 工单号查询。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.store = JsonDocumentStore()
        self.jsonl_path = self.settings.trace_dir / "traces.jsonl"
        self.alert_path = self.settings.trace_dir / "alerts.jsonl"

    def new_trace(self, question: str, device_id: str = "", fault_code: str = "") -> TraceContext:
        return TraceContext(trace_id=_new_id("tr-"), question=question,
                            device_id=device_id, fault_code=fault_code)

    def save(self, trace: TraceContext) -> Dict[str, Any]:
        payload = trace.summary()
        JsonLite.append_jsonl(self.jsonl_path, payload)
        self.store.insert("traces", payload)
        for alert in payload["alerts"]:
            alert["trace_id"] = trace.trace_id
            JsonLite.append_jsonl(self.alert_path, alert)
        return payload

    # ---------------- 查询 ----------------
    def list_traces(self, limit: int = 30) -> List[Dict[str, Any]]:
        rows = JsonLite.read_jsonl(self.jsonl_path)
        return list(reversed(rows))[:limit]

    def get_trace(self, trace_id: str) -> Optional[Dict[str, Any]]:
        for row in reversed(JsonLite.read_jsonl(self.jsonl_path)):
            if row.get("trace_id") == trace_id:
                return row
        return None

    def search(self, keyword: str, limit: int = 20) -> List[Dict[str, Any]]:
        keyword = keyword.strip()
        if not keyword:
            return self.list_traces(limit)
        rows = [r for r in JsonLite.read_jsonl(self.jsonl_path)
                if keyword in str(r.get("device_id", "")) or keyword in str(r.get("fault_code", ""))
                or keyword in str(r.get("workorder_id", "")) or keyword == r.get("trace_id")
                or keyword in str(r.get("question", ""))]
        return list(reversed(rows))[:limit]

    def alerts(self, limit: int = 50) -> List[Dict[str, Any]]:
        return list(reversed(JsonLite.read_jsonl(self.alert_path)))[:limit]

    def metrics(self) -> Dict[str, Any]:
        """监控指标：请求量、成功率、p95、各节点耗时、Token、缓存与安全拦截。"""
        rows = JsonLite.read_jsonl(self.jsonl_path)
        if not rows:
            return {"requests": 0, "success_rate": 0, "p95_ms": 0, "avg_ms": 0,
                    "node_avg_ms": {}, "alerts": 0, "span_error_rate": 0}
        durations = sorted(r.get("total_ms", 0) for r in rows)
        p95 = durations[int(len(durations) * 0.95) - 1] if durations else 0
        ok = sum(1 for r in rows if r.get("status") == "OK")
        node_totals: Dict[str, List[float]] = {}
        errors = total_spans = 0
        for row in rows:
            for span in row.get("spans", []):
                node_totals.setdefault(span["name"], []).append(span["duration_ms"])
                total_spans += 1
                errors += 1 if span["status"] == "ERROR" else 0
        return {
            "requests": len(rows),
            "success_rate": round(ok / len(rows), 4),
            "p95_ms": round(p95, 1),
            "avg_ms": round(sum(durations) / len(durations), 1),
            "node_avg_ms": {k: round(sum(v) / len(v), 1) for k, v in node_totals.items()},
            "alerts": sum(len(r.get("alerts", [])) for r in rows),
            "span_error_rate": round(errors / total_spans, 4) if total_spans else 0,
            "latest": rows[-1].get("started_at"),
        }


_TRACE_STORE: Optional[TraceStore] = None


def get_trace_store() -> TraceStore:
    global _TRACE_STORE
    if _TRACE_STORE is None:
        _TRACE_STORE = TraceStore()
    return _TRACE_STORE
