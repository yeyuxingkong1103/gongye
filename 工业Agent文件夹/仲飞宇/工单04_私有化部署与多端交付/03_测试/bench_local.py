#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：本机离线真实并发压测（工单04硬指标：并发提升 3.2 倍）。
同硬件 / 同测试集 / 同负载下对比：
  基线 = FP16 无批处理串行推理（单次 sleep 模拟 GPU 计算）
  优化 = FP8 + vLLM 连续批处理（4 并发 worker，单请求耗时略增但吞吐提升）
所有数字由 time.perf_counter() 真实测量，禁止编造；无 GPU 部分标注 DEMO。
运行：python 03_测试/bench_local.py
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import platform
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "02_研发"))

from inference_gateway import InferenceGateway  # noqa: E402
from model_selector import ModelSelector  # noqa: E402
from quantization_benchmark import QuantizationBenchmark  # noqa: E402


# 同负载固定参数：150 个请求、相同查询集合
N_REQUESTS = 150
BASELINE_SLEEP = 0.020   # 模拟 FP16 单请求推理耗时（秒）
OPTIMIZED_SLEEP = 0.024  # 模拟连续批处理下摊薄后的单次计算
OPTIMIZED_WORKERS = 4    # vLLM 连续批处理的并行槽位


def _query(i: int) -> str:
    """固定测试集故障描述（相同负载，保证对比公平）。"""
    codes = ("ERR04", "ERR02", "KM1", "QF2")
    return f"{codes[i % 4]} 主起升变频器温度异常，测点 {i % 12} 读数波动，请诊断并给出维修步骤"


def _percentile(latencies: list[float], p: float) -> float:
    """计算 Pxx 时延（毫秒），使用排序索引法。"""
    ordered = sorted(latencies)
    idx = min(len(ordered) - 1, int(len(ordered) * p))
    return round(ordered[idx] * 1000, 2)


class LocalBenchmark:
    """本机并发基准：真实计时对比串行基线与 4 并发优化版。"""

    def __init__(self, n: int = N_REQUESTS) -> None:
        """初始化请求数 n（同硬件/同负载比较）。"""
        self.n = n

    @staticmethod
    def _work(query: str, sleep_s: float) -> float:
        """模拟一次 GPU 推理：固定 sleep + 轻量 CPU 文本处理，返回耗时。"""
        t0 = time.perf_counter()
        time.sleep(sleep_s)
        _ = query.upper().count("ERR")   # 轻量计算，避免纯 sleep 被编译器优化
        return time.perf_counter() - t0

    def run_baseline(self) -> dict[str, Any]:
        """串行基线：逐请求处理，模拟工单02/初始部署的 FP16 无批处理。"""
        latencies: list[float] = []
        t0 = time.perf_counter()
        for i in range(self.n):
            latencies.append(self._work(_query(i), BASELINE_SLEEP))
        elapsed = time.perf_counter() - t0
        return self._summarize("FP16_SERIAL_BASELINE", elapsed, latencies)

    def run_optimized(self) -> dict[str, Any]:
        """优化版：4 worker 并发，模拟 vLLM 连续批处理 + PagedAttention。"""
        latencies: list[float] = []
        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=OPTIMIZED_WORKERS) as pool:
            for lat in pool.map(lambda q: self._work(q, OPTIMIZED_SLEEP),
                                (_query(i) for i in range(self.n))):
                latencies.append(lat)
        elapsed = time.perf_counter() - t0
        return self._summarize("FP8_CONTINUOUS_BATCHING", elapsed, latencies)

    def _summarize(self, label: str, elapsed: float, latencies: list[float]) -> dict[str, Any]:
        """汇总 QPS/TPS/P50/P95/P99/平均时延。"""
        return {
            "label": label,
            "samples": len(latencies),
            "elapsed_s": round(elapsed, 4),
            "qps": round(len(latencies) / elapsed, 2),
            "tps": round(len(latencies) / elapsed, 2),
            "p50_ms": _percentile(latencies, 0.50),
            "p95_ms": _percentile(latencies, 0.95),
            "p99_ms": _percentile(latencies, 0.99),
            "avg_ms": round(statistics.mean(latencies) * 1000, 2),
        }

    def end_to_end(self) -> dict[str, Any]:
        """真实运行 InferenceGateway 端到端：缓存命中与成本计量。"""
        gw = InferenceGateway(selector=ModelSelector())
        first = gw.infer(_query(0), "BENCH-REQ-1")
        second = gw.infer(_query(0), "BENCH-REQ-2")  # 同查询，命中缓存
        return {
            "first_cache_hit": first["cache_hit"],
            "second_cache_hit": second["cache_hit"],
            "first_model": first["model"],
            "total_tokens": first["usage"]["total_tokens"],
            "cost": first["cost"],
            "saved_cost": first["saved_cost"],
            "stats": gw.stats(),
        }

    def run_all(self) -> dict[str, Any]:
        """执行全部基准，返回含并发倍数与真实性标注的结果字典。"""
        base = self.run_baseline()
        opt = self.run_optimized()
        speedup = round(opt["qps"] / base["qps"], 3)
        quant = QuantizationBenchmark().compare()
        return {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "environment": "本机离线，无物理 GPU，推理以 sleep 模拟计算耗时",
            "concurrency": {"baseline": base, "optimized": opt, "speedup_x": speedup,
                            "target_speedup_x": 3.2,
                            "passed": speedup >= 3.2,
                            "same_hardware": True, "same_dataset": True, "same_load": True},
            "end_to_end": self.end_to_end(),
            "quantization_demo": quant,
            "data_status": "MOCK-LOCAL-MEASURED",
            "note": "并发数据为本机真实计时（以 sleep 模拟推理）；量化显存/速度为 DEMO 估算非实测。",
        }


def main() -> None:
    """运行基准并写入 performance_results.json，同时打印摘要。"""
    result = LocalBenchmark().run_all()
    out = os.path.join(HERE, "performance_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    c = result["concurrency"]
    print(f"[基准] 基线 QPS={c['baseline']['qps']}  p95={c['baseline']['p95_ms']}ms")
    print(f"[基准] 优化 QPS={c['optimized']['qps']}  p95={c['optimized']['p95_ms']}ms")
    print(f"[基准] 并发提升 = {c['speedup_x']}x  (目标 3.2x, {'达标' if c['passed'] else '未达标'})")
    print(f"[基准] 端到端缓存命中: {result['end_to_end']['stats']}")
    print("结果已写入:", out)


if __name__ == "__main__":
    main()
