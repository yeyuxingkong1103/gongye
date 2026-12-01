"""
工单03-3 全链路追踪模块。

为每个节点的模型调用、检索、图谱查询、SCADA 调用生成统一 Trace 结构：
trace_id / span_id / 节点名 / 起止时间 / 耗时 / 状态 / Token / 证据摘要。
生产环境可接入 LangSmith 或 OpenTelemetry GenAI 语义约定；本模块输出标准 JSON，
既可直接落盘审计，也可作为 OTel Exporter 的数据源。
"""
import json
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Dict, List

from app import config


class TraceCollector:
    """单次诊断的追踪收集器。"""

    def __init__(self, session_id: str = "", name: str = "diagnosis"):
        self.trace_id = "trace-" + uuid.uuid4().hex[:12]
        self.session_id = session_id
        self.name = name
        self.started_at = datetime.now().isoformat()
        self.spans: List[Dict] = []

    @contextmanager
    def span(self, node: str, evidence_digest: str = "", tokens: int = 0):
        """节点级 Span：自动记录耗时与异常状态。"""
        span = {
            "trace_id": self.trace_id,
            "span_id": "span-" + uuid.uuid4().hex[:8],
            "node": node,
            "start_time": datetime.now().isoformat(),
            "status": "OK",
            "tokens": tokens,
            "evidence_digest": evidence_digest,
        }
        started = time.perf_counter()
        try:
            yield span
        except Exception as exc:
            span["status"] = "ERROR"
            span["error"] = str(exc)
            raise
        finally:
            span["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
            span["end_time"] = datetime.now().isoformat()
            self.spans.append(span)

    def finish(self, status: str = "OK") -> Dict:
        """结束追踪并落盘。"""
        payload = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "name": self.name,
            "started_at": self.started_at,
            "finished_at": datetime.now().isoformat(),
            "status": status,
            "total_duration_ms": round(sum(s["duration_ms"] for s in self.spans), 2),
            "span_count": len(self.spans),
            "spans": self.spans,
        }
        path = config.TRACE_DIR / f"{self.trace_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return payload


class TraceRegistry:
    """追踪注册表：按 trace_id 存取，供节点与接口共享。"""

    def __init__(self):
        self._items: Dict[str, TraceCollector] = {}

    def create(self, session_id: str = "") -> TraceCollector:
        collector = TraceCollector(session_id=session_id)
        self._items[collector.trace_id] = collector
        return collector

    def get(self, trace_id: str) -> TraceCollector:
        return self._items.get(trace_id)

    def load(self, trace_id: str) -> Dict:
        """读取已落盘的追踪文件（用于接口查询）。"""
        path = config.TRACE_DIR / f"{trace_id}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        collector = self._items.get(trace_id)
        return {"trace_id": trace_id, "spans": collector.spans if collector else []}


_registry = None


def get_registry() -> TraceRegistry:
    """获取追踪注册表单例。"""
    global _registry
    if _registry is None:
        _registry = TraceRegistry()
    return _registry


@contextmanager
def node_span(trace_id: str, node: str, evidence_digest: str = "", tokens: int = 0):
    """便捷上下文：节点名 + 追踪 ID 直接生成 Span。"""
    collector = get_registry().get(trace_id)
    if not collector:
        yield {}
        return
    with collector.span(node, evidence_digest, tokens) as span:
        yield span
