"""进程内真实请求指标；不生成预置流量或虚构准确率。"""
from __future__ import annotations

import threading
from collections import Counter, defaultdict


class RuntimeMetrics:
    """线程安全记录每个操作的次数、错误和耗时。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._operations: Counter = Counter()
        self._errors: Counter = Counter()
        self._latencies: dict[str, list[float]] = defaultdict(list)

    def record(self, operation: str, elapsed_ms: float, error: bool = False) -> None:
        """每次 HTTP 请求结束记录实际耗时，延迟序列最多保留一千个样本。"""
        with self._lock:
            self._operations[operation] += 1
            if error:
                self._errors[operation] += 1
            values = self._latencies[operation]
            values.append(round(elapsed_ms, 3))
            if len(values) > 1000:
                del values[:100]

    def snapshot(self) -> dict:
        """计算当前进程汇总和 P95；无请求时明确返回零。"""
        with self._lock:
            all_latencies = sorted(value for values in self._latencies.values() for value in values)
            return {
                "request_count": sum(self._operations.values()),
                "error_count": sum(self._errors.values()),
                "latency": {
                    "average_ms": round(sum(all_latencies) / max(1, len(all_latencies)), 3),
                    "p95_ms": all_latencies[min(len(all_latencies) - 1, int(len(all_latencies) * 0.95))] if all_latencies else 0,
                },
                "operations": {
                    name: {"count": count, "errors": self._errors[name]} for name, count in self._operations.items()
                },
                "exporter": "LOCAL",
                "external_otel": "NOT_CONFIGURED",
            }
