#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HTTP 性能压测：多线程并发请求 /knowledge/search，输出 QPS 与 P95 延迟。"""
from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]


def worker(url: str, query: str, stop_at: float, latencies: list, errors: list,
           lock: threading.Lock, method: str = "POST"):
    session = requests.Session()
    while time.time() < stop_at:
        start = time.perf_counter()
        try:
            if method.upper() == "GET":
                response = session.get(url, timeout=10)
            else:
                response = session.post(url, json={"query": query, "top_k": 3}, timeout=10)
            latency = (time.perf_counter() - start) * 1000
            with lock:
                latencies.append(latency)
                if response.status_code != 200:
                    errors.append(f"HTTP {response.status_code}")
        except Exception as exc:  # 记录连接失败等异常
            with lock:
                errors.append(f"{type(exc).__name__}: {exc}")


def percentile(values: list, ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * ratio))
    return round(ordered[index], 2)


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8031/api/v1/knowledge/search")
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--query", default="变频器 ERR04 过流 怎么处理")
    parser.add_argument("--out", default="优化/data/eval/perf_results.json")
    parser.add_argument("--method", default="POST")
    args = parser.parse_args()

    for _ in range(3):  # 预热：加载 Embedding 模型与向量库
        if args.method.upper() == "GET":
            requests.get(args.url, timeout=30)
        else:
            requests.post(args.url, json={"query": args.query, "top_k": 3}, timeout=30)

    latencies, errors = [], []
    lock = threading.Lock()
    stop_at = time.time() + args.duration
    threads = [threading.Thread(target=worker, args=(args.url, args.query, stop_at,
                                                     latencies, errors, lock, args.method))
               for _ in range(args.concurrency)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - start

    result = {
        "endpoint": args.url, "concurrency": args.concurrency, "duration_s": round(elapsed, 2),        "requests": len(latencies) + len(errors), "success": len(latencies),
        "errors": len(errors), "error_rate": round(len(errors) / max(1, len(latencies) + len(errors)), 4),
        "qps": round(len(latencies) / elapsed, 2),
        "p50_ms": percentile(latencies, 0.50), "p95_ms": percentile(latencies, 0.95),
        "p99_ms": percentile(latencies, 0.99),
        "mean_ms": round(statistics.mean(latencies), 2) if latencies else 0,
        "max_ms": round(max(latencies), 2) if latencies else 0,
    }
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    main()
