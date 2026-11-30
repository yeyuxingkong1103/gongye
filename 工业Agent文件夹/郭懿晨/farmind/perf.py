"""并发压测工具。

用线程池对同一请求函数施加并发负载，统计 QPS、成功率与 p50/p95/p99
时延，产出可复现的性能数据（对应工单 02/05/07/08 的性能与压力测试）。
与 JMeter 结论口径一致，便于对照。
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable, Dict, List


@dataclass
class PerfResult:
    """一次压测的结果汇总。"""
    total: int
    concurrency: int
    success: int
    failed: int
    duration_s: float
    latencies_ms: List[float] = field(default_factory=list)

    @staticmethod
    def _percentile(values: List[float], p: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        idx = min(len(ordered) - 1, int(round((p / 100) * (len(ordered) - 1))))
        return round(ordered[idx], 2)

    @property
    def qps(self) -> float:
        return round(self.total / self.duration_s, 2) if self.duration_s > 0 else 0.0

    @property
    def success_rate(self) -> float:
        return round(self.success / self.total, 4) if self.total else 0.0

    @property
    def p50(self) -> float:
        return self._percentile(self.latencies_ms, 50)

    @property
    def p95(self) -> float:
        return self._percentile(self.latencies_ms, 95)

    @property
    def p99(self) -> float:
        return self._percentile(self.latencies_ms, 99)

    def to_dict(self) -> dict:
        return {
            "total": self.total, "concurrency": self.concurrency,
            "success": self.success, "failed": self.failed,
            "duration_s": round(self.duration_s, 3), "qps": self.qps,
            "success_rate": self.success_rate,
            "p50_ms": self.p50, "p95_ms": self.p95, "p99_ms": self.p99,
        }


class LoadTester:
    """并发压测器。"""

    def __init__(self, func: Callable[[], object]) -> None:
        """func 为单次请求的闭包（通常是一个 HTTP 调用或服务方法）。"""
        self.func = func

    def run(self, total: int = 100, concurrency: int = 10) -> PerfResult:
        """执行压测：共 total 次请求，最大并发 concurrency。"""
        latencies: List[float] = []
        success = 0
        failed = 0
        start = time.perf_counter()

        def one() -> float:
            t0 = time.perf_counter()
            self.func()
            return (time.perf_counter() - t0) * 1000

        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
            futures = [pool.submit(one) for _ in range(total)]
            for fut in as_completed(futures):
                try:
                    latencies.append(fut.result())
                    success += 1
                except Exception:
                    failed += 1
        duration = time.perf_counter() - start
        return PerfResult(
            total=total, concurrency=concurrency, success=success,
            failed=failed, duration_s=duration, latencies_ms=latencies,
        )


def sweep(func: Callable[[], object], levels: List[int], total: int = 200) -> Dict[int, PerfResult]:
    """并发梯度扫描：返回 {并发数: 结果}，用于绘制时延/QPS 曲线。"""
    results: Dict[int, PerfResult] = {}
    for c in levels:
        results[c] = LoadTester(func).run(total=total, concurrency=c)
    return results
