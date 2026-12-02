"""统一 Trace 结构（trace_id/span_id/节点/起止/耗时/状态/token/证据摘要）。"""
from __future__ import annotations
import json
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .config import ARTIFACTS


class Tracer:
    def __init__(self, trace_id: str | None = None):
        self.trace_id = trace_id or uuid.uuid4().hex[:16]
        self.spans: list[dict] = []

    @contextmanager
    def span(self, name: str, **attrs):
        sp = {
            "span_id": uuid.uuid4().hex[:12], "trace_id": self.trace_id,
            "name": name, "start": time.time(), "status": "ok",
            "attrs": attrs,
        }
        try:
            yield sp
        except Exception as e:  # noqa: BLE001
            sp["status"] = "error"
            sp["error"] = f"{type(e).__name__}: {e}"
            raise
        finally:
            sp["end"] = time.time()
            sp["duration_ms"] = int((sp["end"] - sp["start"]) * 1000)
            self.spans.append(sp)

    def result(self, **extra) -> dict:
        return {"trace_id": self.trace_id, "spans": self.spans, **extra}

    def save(self, filename: str = "traces.jsonl", **extra) -> Path:
        p = ARTIFACTS / filename
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(self.result(**extra), ensure_ascii=False) + "\n")
        return p
