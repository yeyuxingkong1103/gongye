# -*- coding: utf-8 -*-
"""统一 Trace：OpenTelemetry GenAI 语义约定 + 本地 JSONL 落地。

选型理由（与 LangSmith 二选一）：OTel 是厂商中立的开放标准，支持离线运行、
可直接导出到 Jaeger/Tempo/云厂商后端；本机无 LangSmith Key，故采用 OTel 语义
字段并落 JSONL，后续接 OTLP Exporter 即可，不绑定 SaaS。

每个节点产生一个 span：trace_id / span_id / parent_span_id / 节点名 / 起止时间 /
耗时 / 状态 / Token / 证据摘要，禁止只打印散乱日志。
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
import contextvars
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from .config import CONFIG
from .utils import now_iso, truncate

try:  # OTel API 可选；默认只记录语义字段，设置 WO033_OTEL=1 才向真实 Collector 导出
    if os.getenv("WO033_OTEL", "0") == "1":
        from opentelemetry import trace as otel_trace
        _OTEL_TRACER = otel_trace.get_tracer("wo033.agent")
    else:
        _OTEL_TRACER = None
except Exception:  # pragma: no cover
    _OTEL_TRACER = None


def _new_id() -> str:
    return uuid.uuid4().hex


def _new_trace_id() -> str:
    return uuid.uuid4().hex


class TraceRecorder:
    """线程安全的 Trace 收集器；每个诊断任务一个实例。"""

    def __init__(self, trace_id: str = "", name: str = "wo033-diagnosis",
                 persist: bool = True) -> None:
        self.trace_id = trace_id or f"TR-{_new_trace_id()[:16]}"
        self.name = name
        self.persist = persist
        self.spans: List[Dict] = []
        self._stack: List[str] = []
        self._lock = threading.Lock()
        self.started_at = now_iso()
        self._start_perf = time.perf_counter()
        self.metadata: Dict = {}

    def set_metadata(self, **kwargs) -> None:
        self.metadata.update(kwargs)

    @contextmanager
    def span(self, name: str, node: str = "", attributes: Optional[Dict] = None,
             parent_span_id: str = "") -> Iterator[Dict]:
        span_id = _new_id()[:16]
        parent = parent_span_id or (self._stack[-1] if self._stack else "")
        record: Dict = {
            "trace_id": self.trace_id, "span_id": span_id, "parent_span_id": parent,
            "name": name, "node": node or name, "start_time": now_iso(),
            "status": "OK", "tokens": {"input": 0, "output": 0},
            "attributes": attributes or {}, "evidence_summary": "",
        }
        started = time.perf_counter()
        otel_ctx = None
        if _OTEL_TRACER is not None:
            otel_ctx = _OTEL_TRACER.start_as_current_span(f"wo033.{node or name}")
            otel_ctx.__enter__()
        with self._lock:
            self._stack.append(span_id)
        try:
            yield record
        except Exception as exc:
            record["status"] = "ERROR"
            record["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            with self._lock:
                if span_id in self._stack:
                    self._stack.remove(span_id)
            record["end_time"] = now_iso()
            record["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
            with self._lock:
                self.spans.append(record)
            if otel_ctx is not None:
                if record["status"] == "ERROR":
                    try:
                        otel_ctx.__exit__(Exception, Exception(record.get("error", "")), None)
                    except Exception:
                        otel_ctx.__exit__(None, None, None)
                else:
                    otel_ctx.__exit__(None, None, None)

    def add_tokens(self, span: Dict, input_tokens: int = 0, output_tokens: int = 0) -> None:
        span["tokens"]["input"] += int(input_tokens)
        span["tokens"]["output"] += int(output_tokens)

    def summarize(self) -> Dict:
        input_tokens = sum(s["tokens"].get("input", 0) for s in self.spans)
        output_tokens = sum(s["tokens"].get("output", 0) for s in self.spans)
        return {
            "trace_id": self.trace_id, "name": self.name,
            "started_at": self.started_at,
            "duration_ms": round((time.perf_counter() - self._start_perf) * 1000, 2),
            "span_count": len(self.spans),
            "error_spans": sum(1 for s in self.spans if s["status"] == "ERROR"),
            "tokens": {"input": input_tokens, "output": output_tokens,
                       "total": input_tokens + output_tokens},
            "spans": self.spans,
            **self.metadata,
        }

    def persist_jsonl(self, directory: Optional[Path] = None) -> str:
        if not self.persist:
            return ""
        directory = Path(directory or CONFIG.TRACE_DIR)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"trace_{datetime.now().strftime('%Y%m%d')}.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(self.summarize(), ensure_ascii=False, default=str) + "\n")
        return str(path)

    @staticmethod
    def evidence_digest(evidence: List[Dict], limit: int = 3) -> str:
        parts = [f"{e.get('evidence_type')}:{e.get('source')}" for e in evidence[:limit]]
        return truncate(" | ".join(parts), 180)


def new_trace(name: str = "wo033-diagnosis", persist: bool = True) -> TraceRecorder:
    return TraceRecorder(name=name, persist=persist)


_CURRENT_TRACE: contextvars.ContextVar = contextvars.ContextVar("wo033_trace", default=None)


def set_current_trace(recorder: TraceRecorder):
    return _CURRENT_TRACE.set(recorder)


def reset_current_trace(token) -> None:
    _CURRENT_TRACE.reset(token)


def get_current_trace() -> Optional[TraceRecorder]:
    return _CURRENT_TRACE.get()
