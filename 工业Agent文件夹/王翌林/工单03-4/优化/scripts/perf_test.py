# -*- coding: utf-8 -*-
"""HTTP 压测：并发请求库存查询接口，输出 QPS 与 P50/P95/P99。

用法：
    python3 优化/scripts/perf_test.py --url http://127.0.0.1:8034 \
        --requests 300 --concurrency 30
需先 bash 部署/start_all.sh 启动服务。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo034.common.config import CONFIG  # noqa: E402
from wo034.common.utils import json_write, now_iso, percentile  # noqa: E402

PARTS = ["SP-INV-IGBT-03", "SP-DRV-VFD-G120-5K5", "SP-LV-MCCB-NSX100F",
         "SP-PLC-CPU-S71200-1214C", "SP-PWR-DR120-24"]
SITES = ["华东", "华南", "西南"]


async def _one(client: httpx.AsyncClient, index: int, results: list) -> None:
    part = PARTS[index % len(PARTS)]
    site = SITES[index % len(SITES)]
    started = time.perf_counter()
    try:
        resp = await client.get("/api/v1/spares/query",
                                params={"part_no": part, "site_id": site, "quantity": 1})
        latency = (time.perf_counter() - started) * 1000
        results.append({"status": resp.status_code, "latency_ms": latency,
                        "ok": resp.status_code == 200})
    except Exception as exc:
        results.append({"status": 0, "latency_ms": (time.perf_counter() - started) * 1000,
                        "ok": False, "error": str(exc)[:120]})


async def run(base_url: str, requests: int, concurrency: int) -> dict:
    results: list = []
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(base_url=base_url, timeout=20.0) as client:
        async def worker(index: int) -> None:
            async with semaphore:
                await _one(client, index, results)

        started = time.perf_counter()
        await asyncio.gather(*(worker(i) for i in range(requests)))
        elapsed = time.perf_counter() - started
    latencies = [r["latency_ms"] for r in results if r["ok"]]
    failures = [r for r in results if not r["ok"]]
    report = {
        "generated_at": now_iso(), "base_url": base_url, "concurrency": concurrency,
        "requests": requests, "success": len(latencies), "failures": len(failures),
        "elapsed_s": round(elapsed, 3),
        "qps": round(len(results) / max(elapsed, 1e-6), 2),
        "p50_ms": percentile(latencies, 50), "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "avg_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "error_samples": [f.get("error") or f.get("status") for f in failures[:5]],
    }
    json_write(CONFIG.EVAL_DIR / "perf_report.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=f"http://{CONFIG.API_HOST}:{CONFIG.API_PORT}")
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--concurrency", type=int, default=30)
    args = parser.parse_args()
    report = asyncio.run(run(args.url, args.requests, args.concurrency))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
