#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HTTP 并发压测：统计 QPS、P50/P95、错误率，并写入 perf_results.json。"""
from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]


def worker(url: str, query: str, stop_at: float, latencies: list, errors: list, lock: threading.Lock):
    while time.time() < stop_at:
        t0 = time.perf_counter()
        try:
            r = requests.post(url, json={"query": query}, timeout=30)
            r.raise_for_status()
        except Exception as exc:
            with lock:
                errors.append(str(exc))
        finally:
            with lock:
                latencies.append((time.perf_counter() - t0) * 1000)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8030/api/v1/diagnose")
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--duration", type=int, default=20)
    parser.add_argument("--query", default="主起升变频器跳红灯报04，设备启动不了")
    args = parser.parse_args()

    latencies, errors, lock = [], [], threading.Lock()
    stop_at = time.time() + args.duration
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for _ in range(args.concurrency):
            pool.submit(worker, args.url, args.query, stop_at, latencies, errors, lock)
    elapsed = time.time() - t0
    lat = sorted(latencies)
    result = {
        "url": args.url, "concurrency": args.concurrency, "duration_s": round(elapsed, 2),
        "requests": len(lat), "errors": len(errors),
        "qps": round(len(lat) / elapsed, 3),
        "error_rate": round(len(errors) / max(1, len(lat)), 4),
        "p50_ms": round(statistics.median(lat), 2) if lat else None,
        "p95_ms": round(lat[int(0.95 * (len(lat) - 1))], 2) if lat else None,
        "avg_ms": round(sum(lat) / len(lat), 2) if lat else None,
        "max_ms": round(max(lat), 2) if lat else None,
    }
    (ROOT / "优化/perf_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
