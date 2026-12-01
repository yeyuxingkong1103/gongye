# -*- coding: utf-8 -*-
"""全链路 Trace 采集器（OpenTelemetry GenAI 语义约定兼容的最小实现）。

为什么自研而不直接接 LangSmith？
* 私有化交付要求数据不出内网，本地 JSONL + 兼容字段最小依赖即可落地；
* 结构与 OTel GenAI 的 ``trace_id / span_id / gen_ai.*`` 字段对齐，
  后续可零改造切换到 OpenTelemetry Collector 或 Langfuse。

每条 Trace 记录一次"用户提问 → 诊断结果"的完整链路，包含各节点耗时、
状态、Token、证据摘要，供工单 05 的 Badcase 定位与质量门禁使用。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


class TraceSpan:
    """单个执行节点（span）。"""

    def __init__(self, trace_id: str, name: str) -> None:
        self.trace_id = trace_id
        self.span_id = uuid.uuid4().hex[:16]
        self.name = name
        self.start = time.time()
        self.end: Optional[float] = None
        self.status = "OK"
        self.attributes: Dict[str, Any] = {}
        self.error: Optional[str] = None

    def finish(self, status: str = "OK", error: str | None = None) -> None:
        self.end = time.time()
        self.status = status
        self.error = error

    @property
    def duration_ms(self) -> float:
        return round(((self.end or time.time()) - self.start) * 1000, 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "name": self.name,
            "start_time": round(self.start, 3),
            "duration_ms": self.duration_ms,
            "status": self.status,
            "error": self.error,
            "attributes": self.attributes,
        }


class TraceRecorder:
    """Trace 记录器：线程安全，落盘 JSONL，并提供按 trace_id 查询。"""

    def __init__(self, trace_file: str | Path) -> None:
        self.path = Path(trace_file)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._spans: Dict[str, List[TraceSpan]] = {}

    def new_trace(self) -> str:
        trace_id = uuid.uuid4().hex
        with self._lock:
            self._spans[trace_id] = []
        return trace_id

    @contextmanager
    def span(self, trace_id: str, name: str, **attributes: Any) -> Iterator[TraceSpan]:
        """上下文管理器：自动记录起止时间与异常状态。"""
        span = TraceSpan(trace_id, name)
        span.attributes.update(attributes)
        try:
            yield span
            span.finish("OK")
        except Exception as exc:                      # noqa: BLE001 - 需要记录任意异常
            span.finish("ERROR", f"{type(exc).__name__}: {exc}")
            raise
        finally:
            with self._lock:
                self._spans.setdefault(trace_id, []).append(span)

    def flush(self, trace_id: str) -> List[Dict[str, Any]]:
        """把一次 Trace 的 span 列表追加写入 JSONL 并返回。"""
        with self._lock:
            spans = self._spans.get(trace_id, [])
        rows = [s.to_dict() for s in spans]
        with self._lock, self.path.open("a", encoding="utf-8") as fp:
            for row in rows:
                fp.write(json.dumps(row, ensure_ascii=False) + "\n")
        return rows

    def query(self, trace_id: str) -> List[Dict[str, Any]]:
        """按 trace_id 查询历史记录（用于工单 05 的链路回溯）。"""
        if not self.path.exists():
            return []
        out = []
        with self.path.open("r", encoding="utf-8") as fp:
            for line in fp:
                if trace_id in line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return out

    def summary(self, trace_id: str) -> Dict[str, Any]:
        """汇总一次 Trace 的总耗时、慢节点与错误节点。"""
        spans = self.query(trace_id)
        if not spans:
            return {"trace_id": trace_id, "spans": 0}
        total = sum(s.get("duration_ms", 0) for s in spans)
        return {
            "trace_id": trace_id,
            "spans": len(spans),
            "total_node_ms": round(total, 2),
            "slow_nodes": [s["name"] for s in spans if s.get("duration_ms", 0) > 3000],
            "error_nodes": [s["name"] for s in spans if s.get("status") == "ERROR"],
            "timeline": [
                {"name": s["name"], "ms": s["duration_ms"], "status": s["status"]}
                for s in sorted(spans, key=lambda x: x["start_time"])
            ],
        }
