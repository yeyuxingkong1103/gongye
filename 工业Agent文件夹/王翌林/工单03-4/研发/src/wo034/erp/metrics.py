# -*- coding: utf-8 -*-
"""ERP 调用指标：并发度、耗时分布、p95、失败/降级次数。"""
from __future__ import annotations

import threading
from typing import Dict, List

from ..common.utils import percentile


class LatencyRecorder:
    """线程安全的轻量指标收集器（供 /metrics 与验收报告使用）。"""

    def __init__(self, name: str = "erp") -> None:
        self.name = name
        self._lock = threading.Lock()
        self.latencies_ms: List[float] = []
        self.failures = 0
        self.fallbacks = 0
        self.calls = 0
        self.max_concurrency = 0

    def record(self, latency_ms: float, status: str = "OK", concurrency: int = 1) -> None:
        with self._lock:
            self.calls += 1
            self.latencies_ms.append(round(float(latency_ms), 2))
            self.max_concurrency = max(self.max_concurrency, int(concurrency))
            if status == "FAIL":
                self.failures += 1
            elif status == "FALLBACK":
                self.fallbacks += 1

    def snapshot(self) -> Dict:
        with self._lock:
            values = list(self.latencies_ms)
        return {
            "name": self.name, "calls": self.calls, "failures": self.failures,
            "fallbacks": self.fallbacks, "max_concurrency": self.max_concurrency,
            "p50_ms": percentile(values, 50), "p95_ms": percentile(values, 95),
            "p99_ms": percentile(values, 99),
            "avg_ms": round(sum(values) / len(values), 2) if values else 0.0,
            "samples": len(values),
        }

    def reset(self) -> None:
        with self._lock:
            self.latencies_ms.clear()
            self.failures = self.fallbacks = self.calls = 0
            self.max_concurrency = 0
