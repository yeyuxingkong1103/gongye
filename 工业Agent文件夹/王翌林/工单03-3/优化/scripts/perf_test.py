#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HTTP 压测脚本（JMeter 的等价/兜底方案）。

用途：本机没有 JMeter 时，用 asyncio + httpx 对已启动服务做等并发压测，输出
QPS、p50/p95/p99、错误率，并写入 优化/reports/perf_test_report.json。
JMeter 可用时优先使用 优化/jmeter/wo033_diagnosis.jmx。

用法：
    python3 优化/scripts/perf_test.py --endpoint health --threads 20 --duration 30
    python3 优化/scripts/perf_test.py --endpoint diagnose --threads 10 --duration 60
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "优化" / "reports" / "perf_test_report.json"
BODY = {
    "query": "主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？",
    "device_id": "EQ-PORT-CRANE-03", "architecture": "single", "mode": "eval",
    "prompt_mode": "none", "scenario": "err04_overheat",
}


def percentile(rows, ratio: float) -> float:
    if not rows:
        return 0.0
    ordered = sorted(rows)
    idx = min(len(ordered) - 1, max(0, int(len(ordered) * ratio) - 1))
    return round(ordered[idx], 2)


async def one(client: httpx.AsyncClient, endpoint: str) -> tuple[bool, float, int]:
    started = time.perf_counter()
    try:
        if endpoint == "health":
            resp = await client.get("/health")
        else:
            resp = await client.post("/api/v1/diagnose", json=BODY)
        ok = resp.status_code == 200 and (endpoint == "health" or resp.json().get("code") == 0)
        return ok, time.perf_counter() - started, resp.status_code
    except Exception:
        return False, time.perf_counter() - started, 0


async def worker(client, endpoint, deadline, latencies, codes):
    while time.time() < deadline:
        ok, cost, status = await one(client, endpoint)
        latencies.append(cost * 1000)
        codes.append(status)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8033")
    parser.add_argument("--endpoint", choices=["health", "diagnose"], default="diagnose")
    parser.add_argument("--threads", type=int, default=10)
    parser.add_argument("--duration", type=int, default=30)
    args = parser.parse_args()

    limits = httpx.Limits(max_connections=args.threads * 2,
                          max_keepalive_connections=args.threads)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=120.0, limits=limits) as client:
        # 预热，避免把首次模型加载计入 QPS
        await one(client, args.endpoint)
        latencies: list[float] = []
        codes: list[int] = []
        started = time.time()
        deadline = started + args.duration
        await asyncio.gather(*[
            worker(client, args.endpoint, deadline, latencies, codes)
            for _ in range(args.threads)])
        wall = time.time() - started

    success = sum(1 for c in codes if c == 200)
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "base_url": args.base_url, "endpoint": args.endpoint,
        "threads": args.threads, "duration_s": args.duration, "wall_s": round(wall, 2),
        "requests": len(codes), "success": success,
        "error_rate": round(1 - success / max(1, len(codes)), 4),
        "qps": round(len(codes) / wall, 2) if wall else 0.0,
        "latency_ms": {
            "avg": round(statistics.fmean(latencies), 2) if latencies else 0.0,
            "p50": percentile(latencies, 0.50), "p95": percentile(latencies, 0.95),
            "p99": percentile(latencies, 0.99),
            "max": round(max(latencies), 2) if latencies else 0.0,
        },
        "http_status": {str(k): codes.count(k) for k in sorted(set(codes))},
        "engine": "asyncio-httpx（JMeter 等价压测）",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
