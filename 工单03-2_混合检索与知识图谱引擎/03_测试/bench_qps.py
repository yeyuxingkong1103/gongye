#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机 QPS 基准：8 并发 worker 持续调用统一检索 API，统计真实 QPS/p50/p95。"""
from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
DEV_DIR = TEST_DIR.parent / "02_研发"
sys.path.insert(0, str(DEV_DIR))

from enhanced_rag_service import EnhancedRAGService  # noqa: E402


async def main() -> None:
    """运行 4 秒压测，输出真实测量数据。"""
    service = EnhancedRAGService(DEV_DIR)
    queries = [json.loads(x)["query"] for x in
               (DEV_DIR / "golden_test_set.jsonl").read_text(
                   encoding="utf-8").splitlines()]
    durations: list[float] = []
    stop_at = time.perf_counter() + 4.0
    counter = {"n": 0}

    async def worker(idx: int) -> None:
        i = idx
        while time.perf_counter() < stop_at:
            q = queries[i % len(queries)]
            t0 = time.perf_counter()
            await service.search_async(q)
            durations.append((time.perf_counter() - t0) * 1000)
            counter["n"] += 1
            i += 1

    t0 = time.perf_counter()
    await asyncio.gather(*(worker(i) for i in range(8)))
    elapsed = time.perf_counter() - t0
    s = sorted(durations)
    report = {
        "concurrency": 8,
        "duration_sec": round(elapsed, 2),
        "total_requests": counter["n"],
        "qps": round(counter["n"] / elapsed, 2),
        "p50_ms": round(statistics.median(s), 2),
        "p95_ms": round(s[min(int(len(s) * 0.95), len(s) - 1)], 2),
        "p99_ms": round(s[min(int(len(s) * 0.99), len(s) - 1)], 2),
        "note": "本机单进程 8 并发教学替身实测；生产集群需以 JMeter 结果为准",
    }
    out = TEST_DIR / "qps_benchmark.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
