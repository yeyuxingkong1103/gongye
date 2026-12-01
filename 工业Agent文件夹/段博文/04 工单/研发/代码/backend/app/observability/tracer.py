"""
OpenTelemetry 兼容的全链路 Trace。

一次用户请求对应一个 trace_id，每个执行节点（检索/图谱/SCADA/LLM/安全/工单）
对应一个 span，记录 parent_span_id、起止时间、状态、异常与业务属性。
落盘为 JSONL，可直接被工单05 的质量平台或 OTel Collector 采集；
配置 OTLP_ENDPOINT 时也可对接 Jaeger/Langfuse 等平台（生产选型见设计文档）。
"""
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app import config

_lock = threading.Lock()
_recent: Dict[str, Dict] = {}          # 最近 trace 的内存索引，加速看板查询
_recent_order: List[str] = []


@dataclass
class Span:
    """单个执行节点。"""
    trace_id: str
    span_id: str
    parent_id: Optional[str]
    name: str
    node: str
    start_ms: float
    attrs: Dict[str, Any] = field(default_factory=dict)
    status: str = "OK"
    error: str = ""
    end_ms: Optional[float] = None

    def finish(self, status: str = "OK", error: str = "") -> None:
        """结束 span 并写盘。"""
        self.end_ms = time.time() * 1000
        self.status = status
        self.error = error
        record = {
            "trace_id": self.trace_id, "span_id": self.span_id,
            "parent_id": self.parent_id, "name": self.name, "node": self.node,
            "start_ms": round(self.start_ms, 3), "end_ms": round(self.end_ms, 3),
            "duration_ms": round(self.end_ms - self.start_ms, 3),
            "status": self.status, "error": self.error,
            "attrs": self.attrs,
            "ts": datetime.now().isoformat(timespec="milliseconds"),
        }
        _append(record)

    def set(self, **attrs: Any) -> None:
        """追加业务属性（token、命中数、置信度等）。"""
        self.attrs.update(attrs)


class Trace:
    """一次请求的 trace 容器。"""

    def __init__(self, name: str, attrs: Dict[str, Any]) -> None:
        self.trace_id = uuid.uuid4().hex
        self.name = name
        self.attrs = attrs
        self.spans: List[Dict] = []
        self.started = time.time()
        self.current_span: Optional[str] = None

    @contextmanager
    def span(self, name: str, node: str, **attrs: Any) -> Iterator[Span]:
        """创建子 span，自动处理异常与父子关系。"""
        sp = Span(self.trace_id, uuid.uuid4().hex[:16], self.current_span, name, node,
                  time.time() * 1000, dict(attrs))
        previous = self.current_span
        self.current_span = sp.span_id
        try:
            yield sp
            sp.finish("OK")
        except Exception as exc:  # 记录异常后继续抛出，由上层决定降级
            sp.finish("ERROR", str(exc))
            raise
        finally:
            self.current_span = previous
            self.spans.append({"span_id": sp.span_id, "name": name, "node": node,
                               "duration_ms": (sp.end_ms or 0) - sp.start_ms,
                               "status": sp.status, "attrs": sp.attrs})

    def finish(self, status: str = "OK", **attrs: Any) -> None:
        """结束 trace 并写入内存索引。"""
        self.attrs.update(attrs)
        tail = {
            "trace_id": self.trace_id, "name": self.name, "kind": "trace",
            "start_ms": self.started * 1000, "end_ms": time.time() * 1000,
            "duration_ms": round((time.time() - self.started) * 1000, 3),
            "status": status, "attrs": self.attrs,
        }
        _append(tail)
        with _lock:
            _recent[self.trace_id] = {"trace": tail, "spans": self.spans}
            _recent_order.append(self.trace_id)
            while len(_recent_order) > 200:
                _recent.pop(_recent_order.pop(0), None)


def _append(record: Dict) -> None:
    """追加写入当日 JSONL。"""
    path = Path(config.TRACE_DIR) / f"trace-{datetime.now():%Y%m%d}.jsonl"
    with _lock:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def start_trace(name: str, **attrs: Any) -> Trace:
    """创建 trace。"""
    return Trace(name, attrs)


def _iter_records() -> Iterator[Dict]:
    """遍历所有 trace 文件（按天）。

    多进程并发追加时可能出现半行/多字节字符被截断，这里按容错模式读取并跳过坏行，
    保证查询链路不会因为个别损坏记录而整体失败。
    """
    for path in sorted(Path(config.TRACE_DIR).glob("trace-*.jsonl")):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue


def get_trace(trace_id: str) -> Optional[Dict]:
    """按 trace_id 查询完整链路（内存优先，落盘兜底）。"""
    if trace_id in _recent:
        return _recent[trace_id]
    trace, spans = None, []
    for rec in _iter_records():
        if rec.get("trace_id") != trace_id:
            continue
        if rec.get("kind") == "trace":
            trace = rec
        else:
            spans.append(rec)
    if not trace:
        return None
    spans.sort(key=lambda s: s.get("start_ms", 0))
    return {"trace": trace, "spans": spans}


def search_traces(device_no: str = "", fault_code: str = "", work_order_id: str = "",
                  limit: int = 20) -> List[Dict]:
    """按设备号/故障码/工单号检索 trace（任务1第3条）。"""
    hits: List[Dict] = []
    for tid, item in list(_recent.items())[::-1]:
        attrs = item["trace"].get("attrs", {})
        if device_no and attrs.get("device_no") != device_no:
            continue
        if fault_code and attrs.get("fault_code", "").upper() != fault_code.upper():
            continue
        if work_order_id and attrs.get("work_order_no") != work_order_id:
            continue
        hits.append(item["trace"])
        if len(hits) >= limit:
            return hits
    for rec in _iter_records():
        if rec.get("kind") != "trace":
            continue
        attrs = rec.get("attrs", {})
        if device_no and attrs.get("device_no") != device_no:
            continue
        if fault_code and attrs.get("fault_code", "").upper() != fault_code.upper():
            continue
        if work_order_id and attrs.get("work_order_no") != work_order_id:
            continue
        if all(h["trace_id"] != rec["trace_id"] for h in hits):
            hits.append(rec)
        if len(hits) >= limit:
            break
    return hits


def otel_resource() -> Dict[str, str]:
    """OTel 资源属性，便于对接 Collector。"""
    return {
        "service.name": "industrial-diagnosis-agent",
        "service.version": config.APP_VERSION,
        "deployment.environment": config.DEPLOY_MODE,
        "gen_ai.system": "vllm",
        "gen_ai.request.model": config.CENTER_MODEL,
        "host.name": os.getenv("HOSTNAME", "factory-inner-net"),
    }
