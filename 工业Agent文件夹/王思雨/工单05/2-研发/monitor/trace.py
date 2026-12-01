"""全链路 Trace 监控（工单05）：trace_id、每节点延迟、LLM I/O、工具调用。

Agent 每步 trace 由 agent/graph.py 产生并经 agent/memory.py 持久化到 docstore ``traces``。
本模块提供查询与统计：按会话/时间检索、节点延迟分布、慢节点识别、trace 导出。
"""
from __future__ import annotations

import time

from industrial_diag.storage import get_doc_store
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)


def _async(coro):
    import asyncio
    try:
        asyncio.get_event_loop()
        running = True
    except RuntimeError:
        running = False
    if running:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            return ex.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


class TraceStore:
    """查询 docstore 中的 trace。"""

    def __init__(self) -> None:
        self._store = get_doc_store()

    def get(self, session_id: str) -> dict | None:
        docs = _async(self._store.find("traces", {"session_id": session_id}, 1)) or []
        return docs[0] if docs else None

    def recent(self, limit: int = 50) -> list[dict]:
        return _async(self._store.find("traces", None, limit)) or []

    def node_latency_stats(self, session_id: str) -> dict:
        trace = self.get(session_id)
        if not trace:
            return {}
        stats: dict[str, list[float]] = {}
        for t in trace.get("trace", []):
            stats.setdefault(t.get("node", "?"), []).append(float(t.get("latency_ms", 0)))
        return {node: {"count": len(v), "avg_ms": round(sum(v) / len(v), 1),
                       "max_ms": round(max(v), 1)} for node, v in stats.items()}

    def slow_nodes(self, session_id: str, threshold_ms: float = 1000) -> list[dict]:
        trace = self.get(session_id)
        if not trace:
            return []
        return [t for t in trace.get("trace", []) if float(t.get("latency_ms", 0)) > threshold_ms]


_trace_store: TraceStore | None = None


def get_trace_store() -> TraceStore:
    global _trace_store
    if _trace_store is None:
        _trace_store = TraceStore()
    return _trace_store


def span(node: str):
    """简易 span 上下文管理器，用于埋点非 Agent 代码路径（如检索子步骤）。"""
    import contextlib

    @contextlib.contextmanager
    def _ctx():
        t0 = time.perf_counter()
        yield {"node": node, "start": t0}
        # 可在此写入 trace；当前由 Agent graph 统一收集

    return _ctx()
