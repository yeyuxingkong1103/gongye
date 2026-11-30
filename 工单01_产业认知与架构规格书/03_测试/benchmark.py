#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 离线性能基准测量（真实本机测量，禁止编造数据）。
由于教学环境未安装 JMeter（jmeter/inventory_api.jmx 已提供），
以本脚本对研发模块的核心纯内存方法做真实测量，输出 QPS/TPS/P95/P99。

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "02_研发"))

from contract_generator import ContractGenerator  # noqa: E402
from data_inventory import DataInventory  # noqa: E402
from roi_calculator import RoiCalculator  # noqa: E402
from slang_dictionary import SlangDictionary  # noqa: E402


class PerformanceBenchmark:
    """纯内存核心方法性能基准测试器。

    职责：用 time.perf_counter_ns 逐次计时，统计 QPS/TPS 与 P95/P99 延迟。
    注意：测量对象为本地研发模块方法，不代表真实 Scada-LTS/ERP/EAM 网络接口性能。
    """

    def __init__(self, iterations: int = 2000) -> None:
        """初始化。

        Args:
            iterations: 每个方法的测量次数（默认 2000）。
        """
        self.iterations = iterations

    def measure(self, func: Callable[[], Any]) -> dict[str, float]:
        """测量单个可调用对象的吞吐与延迟分布。

        Returns:
            含 qps / tps_mean_ms / p50_ms / p95_ms / p99_ms / max_ms 的字典。
        """
        latencies: list[float] = []
        start = time.perf_counter_ns()
        for _ in range(self.iterations):
            t0 = time.perf_counter_ns()
            func()
            latencies.append((time.perf_counter_ns() - t0) / 1_000_000.0)
        total_s = (time.perf_counter_ns() - start) / 1_000_000_000.0
        ordered = sorted(latencies)
        # P95/P99 取排序后对应分位点（最近秩法），避免插值引入虚假精度
        p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
        p99 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))]
        return {
            "iterations": float(self.iterations),
            "total_seconds": round(total_s, 4),
            "qps": round(self.iterations / total_s, 1),
            "tps": round(self.iterations / total_s, 1),
            "mean_ms": round(statistics.mean(latencies), 4),
            "p50_ms": round(ordered[len(ordered) // 2], 4),
            "p95_ms": round(p95, 4),
            "p99_ms": round(p99, 4),
            "max_ms": round(max(latencies), 4),
        }

    def run_all(self) -> dict[str, dict[str, float]]:
        """运行全部 4 个核心方法的基准测量。"""
        roi = RoiCalculator()
        inv = DataInventory()
        slang = SlangDictionary()
        gen = ContractGenerator()
        payload = {
            "fault_classification": {}, "confidence_score": 0.92, "evidence_sources": [],
            "required_spares": [], "estimated_hours_and_level": {},
            "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": True,
                                          "action": "LOTO：断电、挂牌、验电、放电、接地"}],
        }
        return {
            "ROI.summary_table": self.measure(roi.summary_table),
            "Inventory.to_json": self.measure(inv.to_json),
            "Slang.lookup": self.measure(lambda: slang.lookup("接变频器跳红灯报04")),
            "EAM.validate_payload": self.measure(lambda: gen.validate_eam_payload(payload)),
        }


def main() -> None:
    """输出真实测量 JSON（供截图脚本与性能报告引用）。"""
    result = PerformanceBenchmark(iterations=2000).run_all()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
