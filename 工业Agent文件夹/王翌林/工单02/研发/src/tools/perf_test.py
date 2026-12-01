# -*- coding: utf-8 -*-
"""HTTP 并发压测（QPS / 时延）脚本。

对 FastAPI 接口 POST /api/v1/query 做固定时长并发压测，输出 QPS、平均/P95
时延与错误率，结果写入 perf_results.json。等价于 JMeter 线程组压测，
JMeter 计划见 优化/jmeter_mvp.jmx。
"""
import argparse
import json
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

class PerformanceRunner:
    """并发压力测量：每次运行独立持有停止信号、计数及同步锁，避免复跑污染。"""

    def __init__(self, url: str, query: str):
        self.url = url
        self.query = query
        self.stop = threading.Event()
        self.latencies = []
        self.errors = []
        self.counter = {"ok": 0}
        self.lock = threading.Lock()

    def worker(self) -> None:
        payload = {"query": self.query, "top_k": 3, "include_text": False}
        while not self.stop.is_set():
            t0 = time.perf_counter()
            try:
                response = requests.post(self.url, json=payload, timeout=30)
                # 共享结果只在锁内更新，耗时统计只计成功响应。
                with self.lock:
                    if response.status_code != 200:
                        self.errors.append(response.status_code)
                    else:
                        self.counter["ok"] += 1
                        self.latencies.append((time.perf_counter() - t0) * 1000)
            except requests.RequestException as exc:
                with self.lock:
                    self.errors.append(type(exc).__name__)

    def run(self, concurrency: int, duration: int) -> dict:
        self.stop.clear()
        self.latencies.clear()
        self.errors.clear()
        self.counter["ok"] = 0
        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(self.worker) for _ in range(concurrency)]
            time.sleep(duration)
            self.stop.set()
            for future in futures:
                future.result()
        elapsed = time.perf_counter() - start
        ok, errors, latencies = self.counter["ok"], self.errors, self.latencies
        return {
            "url": self.url, "duration_s": round(elapsed, 2), "concurrency": concurrency,
            "success": ok, "errors": len(errors),
            "error_rate": round(len(errors) / max(1, ok + len(errors)) * 100, 2),
            "qps": round(ok / elapsed, 2),
            "latency_ms": {
                "avg": round(statistics.mean(latencies), 2) if latencies else 0,
                "p50": round(percentile(latencies, 50), 2),
                "p95": round(percentile(latencies, 95), 2),
                "max": round(max(latencies), 2) if latencies else 0,
            },
            "sample_errors": errors[:5],
        }


def percentile(values: list, p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    k = (len(values) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def main() -> None:
    parser = argparse.ArgumentParser(description="MVP API 并发压测")
    parser.add_argument("--url", default="http://127.0.0.1:8010/api/v1/query")
    parser.add_argument("--duration", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--query", default="电机轴承温度超过80℃怎么处理？")
    parser.add_argument("--output", default=str(Path(__file__).resolve().parents[3] / "优化" / "perf_results.json"))
    args = parser.parse_args()

    print(f"[perf] {args.concurrency} 并发 × {args.duration}s → {args.url}")
    result = PerformanceRunner(args.url, args.query).run(args.concurrency, args.duration)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
