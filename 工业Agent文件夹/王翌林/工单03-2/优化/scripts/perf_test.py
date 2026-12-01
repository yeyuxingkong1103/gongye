# -*- coding: utf-8 -*-
"""HTTP 压测：并发请求、QPS、P50/P95/P99 与错误率。

用法：
    python3 scripts/perf_test.py --url http://127.0.0.1:8032/api/v1/search \
        --method POST --body '{"query":"变频器 ERR04 过流怎么处理","top_k":3}' \
        --concurrency 20 --duration 30 --out data/eval/perf_results.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path
from typing import Dict, List

import httpx

ROOT = Path(__file__).resolve().parents[2]


async def _worker(client: httpx.AsyncClient, args, deadline: float,
                  latencies: List[float], errors: List[str]) -> None:
    while time.perf_counter() < deadline:
        start = time.perf_counter()
        try:
            if args.method.upper() == "GET":
                resp = await client.get(args.url, params=json.loads(args.body or "{}"))
            else:
                resp = await client.post(args.url, json=json.loads(args.body or "{}"))
            payload = resp.json()
            if resp.status_code != 200 or payload.get("code") not in (0, None):
                errors.append(f"status={resp.status_code} code={payload.get('code')}")
            latencies.append((time.perf_counter() - start) * 1000)
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")


def _pct(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))
    return round(ordered[index], 2)


async def run(args) -> Dict:
    latencies: List[float] = []
    errors: List[str] = []
    timeout = httpx.Timeout(120.0)
    limits = httpx.Limits(max_connections=args.concurrency * 2)
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        deadline = time.perf_counter() + args.duration
        started = time.perf_counter()
        await asyncio.gather(*[
            _worker(client, args, deadline, latencies, errors)
            for _ in range(args.concurrency)
        ])
        elapsed = time.perf_counter() - started
    total = len(latencies) + len(errors)
    return {
        "url": args.url, "method": args.method.upper(), "concurrency": args.concurrency,
        "duration_s": round(elapsed, 2), "requests": total,
        "success": len(latencies), "errors": len(errors),
        "error_samples": errors[:5],
        "qps": round(len(latencies) / elapsed, 2) if elapsed else 0,
        "p50_ms": _pct(latencies, 50), "p95_ms": _pct(latencies, 95),
        "p99_ms": _pct(latencies, 99),
        "mean_ms": round(statistics.fmean(latencies), 2) if latencies else 0,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8032/api/v1/search")
    parser.add_argument("--method", default="POST", choices=["GET", "POST"])
    parser.add_argument("--body", default='{"query":"变频器 ERR04 过流怎么处理","top_k":3}')
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--out", default=str(ROOT / "优化/data/eval/perf_results.json"))
    args = parser.parse_args()
    result = asyncio.run(run(args))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
