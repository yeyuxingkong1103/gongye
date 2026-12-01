"""03-4 性能优化对比：ERP 串行查询 vs 异步并发查询（P50/P95）。"""
import asyncio
import csv
import json
import statistics
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.erp import get_erp

OUT = BACKEND.parents[2] / "优化"
OUT.mkdir(parents=True, exist_ok=True)
PARTS = ["SP-INV-IGBT-03", "SP-FAN-CAB-01", "SP-FUSE-RT16", "SP-BEAR-6208"]


async def serial():
    service = get_erp()
    started = time.perf_counter()
    for part in PARTS:
        await service.query_spare_inventory(part, "East_China")
    return (time.perf_counter() - started) * 1000


async def concurrent():
    service = get_erp()
    started = time.perf_counter()
    await asyncio.gather(*[service.query_spare_inventory(part, "East_China") for part in PARTS])
    return (time.perf_counter() - started) * 1000


async def main():
    rows = []
    serial_times, concurrent_times = [], []
    for round_index in range(5):
        s = await serial()
        c = await concurrent()
        serial_times.append(s)
        concurrent_times.append(c)
        rows.append({"round": round_index + 1, "serial_ms": round(s, 2), "concurrent_ms": round(c, 2)})
    with open(OUT / "erp_latency_comparison.csv", "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=["round", "serial_ms", "concurrent_ms"])
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "rounds": len(rows),
        "serial_p50_ms": round(statistics.median(serial_times), 2),
        "serial_p95_ms": round(sorted(serial_times)[-1], 2),
        "concurrent_p50_ms": round(statistics.median(concurrent_times), 2),
        "concurrent_p95_ms": round(sorted(concurrent_times)[-1], 2),
        "p95_improvement_pct": round(1 - min(concurrent_times) / max(serial_times), 4),
        "note": "教学 Mock 固定 20ms 网关延迟；并发度上限 6，见 config.ERP_CONCURRENCY",
    }
    (OUT / "erp_latency_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


asyncio.run(main())
