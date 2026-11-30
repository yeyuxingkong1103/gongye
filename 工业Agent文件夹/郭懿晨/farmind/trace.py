"""全链路 Trace。

结构化记录一次请求从入口到工单输出的每个节点（检索/图谱/SCADA/LLM/
安全校验/工单生成）的耗时、状态、Token 与证据摘要。结构对齐
OpenTelemetry GenAI 语义约定（trace_id/span_id/parent_span_id/attributes），
便于接入 LangSmith / Langfuse / OTel 后端。
"""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Iterator, List, Optional


@dataclass
class Span:
    """单个执行节点。"""
    trace_id: str
    span_id: str
    name: str
    node: str
    parent_span_id: Optional[str] = None
    start_ms: float = 0.0
    end_ms: float = 0.0
    status: str = "OK"          # OK / ERROR / TIMEOUT / DEGRADED
    attributes: Dict[str, Any] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        return round(self.end_ms - self.start_ms, 3)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["duration_ms"] = self.duration_ms
        return data


class Tracer:
    """Trace 收集器。一个请求创建一个 Tracer，用 span() 包裹每个节点。"""

    def __init__(self, name: str = "diagnosis") -> None:
        self.trace_id = "trace-" + uuid.uuid4().hex[:16]
        self.name = name
        self.spans: List[Span] = []
        self._current_parent: Optional[str] = None

    def start_span(self, name: str, node: str, parent_span_id: Optional[str] = None) -> Span:
        """显式开始一个 span。"""
        span = Span(
            trace_id=self.trace_id, span_id="span-" + uuid.uuid4().hex[:12],
            name=name, node=node,
            parent_span_id=parent_span_id or self._current_parent,
            start_ms=time.perf_counter() * 1000,
        )
        self.spans.append(span)
        return span

    def end_span(self, span: Span, status: str = "OK", **attributes: Any) -> None:
        """结束 span 并写入状态与属性。"""
        span.end_ms = time.perf_counter() * 1000
        span.status = status
        span.attributes.update(attributes)

    @contextmanager
    def span(self, name: str, node: str, **attributes: Any) -> Iterator[Span]:
        """上下文管理器：自动计时并在异常时标记 ERROR。"""
        span = self.start_span(name, node)
        span.attributes.update(attributes)
        prev_parent = self._current_parent
        self._current_parent = span.span_id
        try:
            yield span
            status = span.status if span.status != "OK" else "OK"
            self.end_span(span, status=status)
        except Exception as exc:  # noqa: BLE001  记录任何异常并继续上抛
            self.end_span(span, status="ERROR", error=str(exc))
            raise
        finally:
            self._current_parent = prev_parent

    def mark_degraded(self, span: Span, reason: str) -> None:
        """标记降级（如 Reranker 超时走 fallback）。"""
        span.status = "DEGRADED"
        span.attributes["degraded_reason"] = reason

    # ---------- 输出 ----------
    def to_dict(self) -> dict:
        """导出为可序列化字典（含每个 span 耗时）。"""
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "span_count": len(self.spans),
            "total_duration_ms": round(
                sum(s.duration_ms for s in self.spans if s.parent_span_id is None), 3
            ),
            "spans": [s.to_dict() for s in self.spans],
        }

    def node_timings(self) -> Dict[str, float]:
        """按节点名聚合耗时，用于性能分析。"""
        out: Dict[str, float] = {}
        for s in self.spans:
            out[s.node] = round(out.get(s.node, 0.0) + s.duration_ms, 3)
        return out

    def slowest(self, n: int = 3) -> List[Span]:
        """返回最慢的 n 个 span。"""
        return sorted(self.spans, key=lambda s: s.duration_ms, reverse=True)[:n]
