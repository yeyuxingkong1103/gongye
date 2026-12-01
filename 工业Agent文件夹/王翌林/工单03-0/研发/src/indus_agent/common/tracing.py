# -*- coding: utf-8 -*-
"""统一 Trace 埋点（OpenTelemetry GenAI 语义约定的轻量实现）。

每个节点/工具调用生成一个 Span，字段与 OTel GenAI 约定对齐：
trace_id / span_id / name / start_time / end_time / duration_ms / status /
tokens_in / tokens_out / attributes。Trace 可导出为 JSON，供工单04/05 的
监控与 Badcase 关联分析使用，避免只打印散乱日志。
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class Span:
    """一次可观测操作。"""

    span_id: str
    name: str
    start: float
    end: float = 0.0
    status: str = "OK"
    tokens_in: int = 0
    tokens_out: int = 0
    attributes: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def duration_ms(self) -> float:
        return round((self.end - self.start) * 1000.0, 2) if self.end else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "span_id": self.span_id,
            "name": self.name,
            "start_time": round(self.start, 6),
            "end_time": round(self.end, 6),
            "duration_ms": self.duration_ms,
            "status": self.status,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "attributes": self.attributes,
            "error": self.error,
        }


class Trace:
    """一条完整链路的 Span 集合。"""

    def __init__(self, name: str = "diagnosis", trace_id: Optional[str] = None) -> None:
        self.trace_id = trace_id or uuid.uuid4().hex[:16]
        self.name = name
        self.spans: List[Span] = []
        self.started = time.time()

    def span(self, name: str, **attributes: Any) -> "_SpanCtx":
        return _SpanCtx(self, name, attributes)

    def add(self, span: Span) -> None:
        self.spans.append(span)

    def total_ms(self) -> float:
        if not self.spans:
            return 0.0
        return round(sum(s.duration_ms for s in self.spans), 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.started)),
            "total_span_ms": self.total_ms(),
            "span_count": len(self.spans),
            "spans": [s.to_dict() for s in self.spans],
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


class _SpanCtx:
    """Span 上下文管理器：with trace.span('scada.query', xid=...) as sp: ..."""

    def __init__(self, trace: Trace, name: str, attrs: Dict[str, Any]) -> None:
        self.trace = trace
        self.span = Span(span_id=uuid.uuid4().hex[:8], name=name, start=time.time(),
                         attributes=dict(attrs))

    def __enter__(self) -> Span:
        return self.span

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.span.end = time.time()
        if exc is not None:
            self.span.status = "ERROR"
            self.span.error = f"{exc_type.__name__}: {exc}"
        self.trace.add(self.span)
        return False  # 不吞异常
