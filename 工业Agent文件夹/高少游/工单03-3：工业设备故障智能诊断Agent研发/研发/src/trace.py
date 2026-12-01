# -*- coding: utf-8 -*-
"""Trace span 采集：父子结构、耗时、状态。"""
import time, uuid


class Tracer:
    def __init__(self):
        self.trace_id = uuid.uuid4().hex[:16]
        self.spans = []

    def span(self, name, detail="", status="OK", parent=None):
        s = {"span_id": uuid.uuid4().hex[:8], "trace_id": self.trace_id, "parent_id": parent,
             "name": name, "detail": detail, "status": status, "ts": time.time()}
        self.spans.append(s)
        return s

    def to_dict(self):
        return {"trace_id": self.trace_id, "spans": self.spans,
                "total": len(self.spans)}


def span(name, detail, t0, status="OK"):
    return {"name": name, "detail": detail, "ms": round((time.perf_counter() - t0) * 1000, 1), "status": status}
