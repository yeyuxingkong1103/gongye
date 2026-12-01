# -*- coding: utf-8 -*-
"""SCADA 验收：场景/Quality/阈值/超时降级/并发加速，全部标注 MOCK。"""
from __future__ import annotations

import time
from typing import Dict

from ..common.config import CONFIG
from ..common.utils import json_write, now_iso
from ..scada.service import ScadaService

SCENARIOS = ["err04_overheat", "normal", "stale", "bad_quality", "timeout"]


async def run_scada_eval() -> Dict:
    rows = []
    for scenario in SCENARIOS:
        svc = ScadaService(mode="mock", scenario=scenario, timeout_s=0.02, retries=2,
                           persist_logs=True)
        started = time.perf_counter()
        result = await svc.fetch_for_device("EQ-PORT-CRANE-03")
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        rows.append({
            "scenario": scenario, "data_status": result.get("data_status"),
            "degraded": result.get("degraded"),
            "quality": result.get("quality_summary"),
            "cross_check": result.get("cross_check"),
            "timing": result.get("timing"), "elapsed_ms": elapsed,
            "all_mock": all(p.get("data_status") in {"MOCK", "HISTORICAL"}
                            for p in result.get("points", [])),
            "note": result.get("note"),
        })
    # 并发对比：同一批 8 个测点，并发度 1 vs 8
    concurrency_rows = []
    for concurrency in (1, 8):
        svc = ScadaService(mode="mock", scenario="err04_overheat", timeout_s=1, retries=0,
                           persist_logs=False)
        svc.concurrency = concurrency
        started = time.perf_counter()
        result = await svc.fetch_for_device("EQ-PORT-CRANE-03")
        wall = round((time.perf_counter() - started) * 1000, 2)
        concurrency_rows.append({"concurrency": concurrency, "wall_ms": wall,
                                 "avg_point_ms": (result.get("timing") or {}).get("avg_point_ms"),
                                 "points": len(result.get("points", []))})
    speedup = round(concurrency_rows[0]["wall_ms"] / max(1, concurrency_rows[-1]["wall_ms"]), 2)
    report = {
        "generated_at": now_iso(),
        "policy": "无 WO033_SCADA_URL 时强制 MOCK，并在每个测点/告警标注 dataStatus=MOCK",
        "scenarios": rows,
        "concurrency": {"rows": concurrency_rows, "speedup": speedup},
        "checks": {
            "mock_labeled": all(r["all_mock"] for r in rows),
            "timeout_degraded": next(r for r in rows if r["scenario"] == "timeout")["degraded"],
            "stale_detected": next(r for r in rows if r["scenario"] == "stale")["quality"]["stale"] > 0,
            "bad_quality_detected": next(r for r in rows if r["scenario"] == "bad_quality")["quality"]["bad"] > 0,
        },
    }
    json_write(CONFIG.EVAL_DIR / "scada_report.json", report)
    return report
