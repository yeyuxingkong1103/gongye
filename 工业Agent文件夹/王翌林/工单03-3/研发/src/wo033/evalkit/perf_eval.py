# -*- coding: utf-8 -*-
"""性能压测：并发 1/5/10（直连 Agent），以及语义缓存命中前后对比。"""
from __future__ import annotations

import asyncio
import time
from typing import Dict, List

from ..agent.runner import run_diagnosis
from ..agent.runtime import AgentRuntime
from ..common.config import CONFIG
from ..common.utils import json_write, now_iso, percentile


async def _worker(runtime: AgentRuntime, query: str, idx: int, sem: asyncio.Semaphore) -> Dict:
    async with sem:
        started = time.perf_counter()
        result = await run_diagnosis(runtime, query, session_id=f"PERF-{idx}", mode="eval")
        latency = round((time.perf_counter() - started) * 1000, 2)
        full = result.get("full_state") or {}
        return {"latency_ms": latency, "steps": full.get("steps", 0),
                "tool_calls": full.get("tool_calls", 0),
                "status": result.get("status")}


async def run_perf_eval(runtime: AgentRuntime, queries: List[str], rounds: int = 10) -> Dict:
    # 预热模型与图
    await run_diagnosis(runtime, "预热：变频器报警ERR04", session_id="PERF-WARM", mode="eval")
    rows = []
    for concurrency in (1, 5, 10):
        sem = asyncio.Semaphore(concurrency)
        picked = [queries[(concurrency * 3 + i) % len(queries)] for i in range(rounds)]
        started = time.perf_counter()
        results = await asyncio.gather(*[_worker(runtime, q, f"{concurrency}-{i}", sem)
                                        for i, q in enumerate(picked)])
        wall = round((time.perf_counter() - started) * 1000, 2)
        latencies = [r["latency_ms"] for r in results]
        rows.append({
            "concurrency": concurrency, "requests": rounds, "wall_ms": wall,
            "throughput_rps": round(rounds / (wall / 1000), 3),
            "avg_latency_ms": round(sum(latencies) / len(latencies), 2),
            "p50_latency_ms": percentile(latencies, 50),
            "p95_latency_ms": percentile(latencies, 95),
            "max_latency_ms": max(latencies),
            "avg_steps": round(sum(r["steps"] for r in results) / len(results), 2),
            "avg_tool_calls": round(sum(r["tool_calls"] for r in results) / len(results), 2),
            "errors": sum(1 for r in results if r["status"] not in
                          {"COMPLETED", "WAITING_REVIEW", "COMPLETED_CACHE_HIT"}),
        })
    # 缓存冷/热
    cold_q = queries[0]
    cold_start = time.perf_counter()
    await run_diagnosis(runtime, cold_q, session_id="CACHE-COLD", mode="eval", prompt_mode="compress+cache")
    cold = round((time.perf_counter() - cold_start) * 1000, 2)
    hot_start = time.perf_counter()
    hot_res = await run_diagnosis(runtime, cold_q, session_id="CACHE-HOT", mode="eval",
                                  prompt_mode="compress+cache")
    hot = round((time.perf_counter() - hot_start) * 1000, 2)
    report = {"generated_at": now_iso(), "rows": rows,
              "cache": {"cold_ms": cold, "hot_ms": hot,
                        "speedup": round(cold / max(1, hot), 2),
                        "cache_hit": bool((hot_res.get("full_state") or {}).get("cache_hit")),
                        "stats": runtime.cache.stats()}}
    json_write(CONFIG.EVAL_DIR / "perf_report.json", report)
    return report
