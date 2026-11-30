#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：bench_local.py
用途：诊断Agent 本地性能压测（QPS/TPS/P50/P95/P99/并发），数据来自本机真实测量。
     配套 JMeter 脚本用于 HTTP 层压测；本脚本测 Agent 核心链路纯计算性能。
作者：工业设备故障智能诊断与工单管理Agent 项目组
"""
from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "02_研发"))
from diagnosis_graph import get_diagnosis_graph

QUERY = "主起升汇川变频器跳红灯报04，设备启动不了"


def percentile(data: list[float], p: float) -> float:
    """计算百分位数（简单排序法）。"""
    if not data:
        return 0.0
    s = sorted(data)
    return s[min(len(s) - 1, int(len(s) * p))]


async def bench_batch(graph, n: int) -> dict:
    """并发压测 n 次诊断，统计 QPS 与时延分布。

    参数：
        graph: 诊断图实例。
        n: 请求数。
    返回：
        性能统计 dict。
    """
    latencies: list[float] = []
    t0 = time.perf_counter()

    async def one(i: int) -> None:
        st = time.perf_counter()
        await graph.run(QUERY, f"BENCH-{i:04d}", "EQ-PORT-CRANE-03")
        latencies.append((time.perf_counter() - st) * 1000)

    await asyncio.gather(*(one(i) for i in range(n)))
    elapsed = time.perf_counter() - t0
    return {
        "requests": n,
        "elapsed_sec": round(elapsed, 3),
        "qps": round(n / elapsed, 2),
        "p50_ms": round(percentile(latencies, 0.50), 2),
        "p95_ms": round(percentile(latencies, 0.95), 2),
        "p99_ms": round(percentile(latencies, 0.99), 2),
        "mean_ms": round(statistics.mean(latencies), 2),
        "min_ms": round(min(latencies), 2),
        "max_ms": round(max(latencies), 2),
    }


def main() -> None:
    """主入口：跑多档并发并保存结果。"""
    graph = get_diagnosis_graph()
    results = {"timestamp": datetime.now().isoformat(timespec="seconds"),
               "note": "本机真实测量；LLM/SCADA 为 Mock，非真实外部依赖", "levels": {}}
    for n in [10, 50, 100]:
        results["levels"][str(n)] = asyncio.run(bench_batch(graph, n))
        print(f"并发 {n}: QPS={results['levels'][str(n)]['qps']} "
              f"P95={results['levels'][str(n)]['p95_ms']}ms")
    out = os.path.join(os.path.dirname(__file__), "performance_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("结果已保存:", out)


if __name__ == "__main__":
    main()
