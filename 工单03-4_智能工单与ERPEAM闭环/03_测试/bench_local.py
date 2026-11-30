#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单03-4 本机离线性能基准（真实测量，禁止编造）。
测量：工单生成 QPS/TPS/P50/P95/P99；ERP 并发查询 P95/P99 与并发度。
运行：python 03_测试/bench_local.py
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "02_研发"))

from erp_inventory_tool import ERPInventoryTool  # noqa: E402
from mock_storage import InMemoryMongoDB, InMemoryMySQL, InMemoryRedis, PerformanceMonitor  # noqa: E402
from workorder_generator import WorkorderGenerator  # noqa: E402

N_WORKORDER = 300   # 工单生成样本数
N_ERP = 300         # ERP 查询样本数
CONCURRENCY = 32    # ERP 并发度


def percentile(values: list[float], p: float) -> float:
    """计算分位数（线性插值），单位 ms。"""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    idx = (len(ordered) - 1) * p
    lo, hi = int(idx), min(int(idx) + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 3)


class Benchmark:
    """性能基准执行器：顺序/并发两套测量流程。"""

    def __init__(self) -> None:
        """初始化独立存储，避免与演示数据互相干扰。"""
        self.mysql = InMemoryMySQL()
        self.redis = InMemoryRedis()
        self.mongo = InMemoryMongoDB()
        self.monitor = PerformanceMonitor()
        self.generator = WorkorderGenerator(self.mysql, self.redis, self.mongo)
        self.erp = ERPInventoryTool(self.mongo, self.redis, self.monitor)
        self.base: dict[str, Any] = {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "data_status": "MOCK",
            "note": "本机离线实测；非企业真实环境，无真实 ERP/EAM/SCADA",
        }

    def _diagnosis(self, i: int) -> dict[str, Any]:
        """构造第 i 个诊断 JSON（幂等键唯一）。"""
        return {"diagnosis_id": f"BENCH-{i}", "device_id": f"DEV-{i}",
                "site_id": "East_China", "fault_classification": "变频器过流故障",
                "fault_code": "ERR04", "confidence_score": 0.95,
                "evidence_sources": ["SCADA:PT-01"],
                "repair_steps_with_safety": ["断电验电"],
                "safety_warnings": ["断电挂牌"],
                "required_spares": ["SP-INV-IGBT-03"], "estimated_hours": 3.0,
                "urgency_level": "P1"}

    def bench_workorder_sequential(self) -> dict[str, Any]:
        """工单生成顺序吞吐测量。"""
        latencies: list[float] = []
        start = time.perf_counter()
        for i in range(N_WORKORDER):
            t0 = time.perf_counter()
            self.generator.generate(self._diagnosis(i), "bench")
            latencies.append((time.perf_counter() - t0) * 1000)
        elapsed = time.perf_counter() - start
        return self._summarize("workorder_sequential", latencies, elapsed, N_WORKORDER)

    def bench_workorder_concurrent(self, workers: int = CONCURRENCY) -> dict[str, Any]:
        """工单生成并发吞吐测量（线程池模拟并发请求）。"""
        latencies: list[float] = []
        lock = __import__("threading").Lock()

        def one(i: int) -> None:
            t0 = time.perf_counter()
            self.generator.generate(self._diagnosis(N_WORKORDER + i), "bench")
            with lock:
                latencies.append((time.perf_counter() - t0) * 1000)

        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(one, range(N_WORKORDER)))
        elapsed = time.perf_counter() - start
        return self._summarize("workorder_concurrent", latencies, elapsed, N_WORKORDER)

    async def _erp_one(self, i: int) -> float:
        """单次 ERP 查询（并发任务），返回耗时 ms。"""
        t0 = time.perf_counter()
        await self.erp.query_spare_inventory("SP-MTR-7.5KW", "East_China")
        return (time.perf_counter() - t0) * 1000

    def bench_erp_concurrent(self) -> dict[str, Any]:
        """ERP 异步并发查询测量（并发度 4 子任务 x N 请求）。"""
        async def run() -> list[float]:
            return await asyncio.gather(*(self._erp_one(i) for i in range(N_ERP)))
        start = time.perf_counter()
        latencies = asyncio.run(run())
        elapsed = time.perf_counter() - start
        result = self._summarize("erp_concurrent", latencies, elapsed, N_ERP)
        result["sub_query_concurrency"] = 4
        result["monitor_p95_ms"] = self.monitor.percentile("erp_query", 0.95)
        return result

    @staticmethod
    def _summarize(name: str, latencies: list[float], elapsed: float, count: int) -> dict[str, Any]:
        """汇总 QPS/TPS/分位数据。"""
        return {"name": name, "samples": count, "elapsed_s": round(elapsed, 4),
                "qps": round(count / elapsed, 2), "tps": round(count / elapsed, 2),
                "avg_ms": round(statistics.mean(latencies), 3),
                "p50_ms": percentile(latencies, 0.50),
                "p95_ms": percentile(latencies, 0.95),
                "p99_ms": percentile(latencies, 0.99),
                "min_ms": round(min(latencies), 3), "max_ms": round(max(latencies), 3)}

    def run_all(self) -> dict[str, Any]:
        """顺序执行三套基准并返回完整结果。"""
        result = dict(self.base)
        result["workorder_sequential"] = self.bench_workorder_sequential()
        result["workorder_concurrent"] = self.bench_workorder_concurrent()
        result["erp_concurrent"] = self.bench_erp_concurrent()
        result["workorder_total"] = len(self.mysql.rows)
        return result


def main() -> None:
    """执行基准并输出 JSON 文件与控制台摘要。"""
    result = Benchmark().run_all()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "performance_results.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    for key in ["workorder_sequential", "workorder_concurrent", "erp_concurrent"]:
        item = result[key]
        print(f"[{key}] QPS={item['qps']} TPS={item['tps']} P50={item['p50_ms']}ms "
              f"P95={item['p95_ms']}ms P99={item['p99_ms']}ms AVG={item['avg_ms']}ms")
    print("结果已写入:", path)


if __name__ == "__main__":
    main()
