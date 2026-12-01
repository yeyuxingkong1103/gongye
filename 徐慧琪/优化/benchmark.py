"""真实检索基准：比较冷查询与缓存热查询，并计算可复现 Hit@3。"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "研发"))
from industrial_core.knowledge import KnowledgeBase


class RetrievalBenchmark:
    """固定四组带标准答案的查询，指标仅来自本次真实运行。"""

    GOLDEN = [
        ("电机轴承座温度超过80度并伴随咔哒异响", "CASE-04"),
        ("PLC CPU 的 SF/ERR 红灯亮且设备停机", "CASE-11"),
        ("模拟量输入漂移跳变且屏蔽层两端接地", "CASE-15"),
        ("绕线式电机集电环冒火花且碳刷磨损", "CASE-10"),
        ("电机振动速度超过4.5mm/s且地脚松动", "CASE-05"),
        ("接近开关误动作或者不复位", "CASE-41"),
    ]

    def __init__(self, rounds: int = 5) -> None:
        self.knowledge = KnowledgeBase(ROOT / "Electrical-Equipment-Maintenance-System-main" / "Electrical-Equipment-Maintenance-System-main")
        self.rounds = rounds

    def run(self) -> dict:
        """先运行冷查询计算 Hit@3，再多轮热查询测量缓存延迟。"""
        cold_times = []
        hits = 0
        rows = []
        for query, expected in self.GOLDEN:
            started = time.perf_counter()
            result = self.knowledge.search(query, 3)
            elapsed = (time.perf_counter() - started) * 1000
            cold_times.append(elapsed)
            actual = [item["case_id"] for item in result]
            matched = expected in actual
            hits += int(matched)
            rows.append({"query": query, "expected": expected, "actual": actual, "hit": matched, "cold_ms": round(elapsed, 3)})
        warm_times = []
        for _ in range(self.rounds):
            for query, _ in self.GOLDEN:
                started = time.perf_counter()
                self.knowledge.search(query, 3)
                warm_times.append((time.perf_counter() - started) * 1000)
        return {
            "run_at": datetime.now(timezone.utc).isoformat(),
            "status": "REAL_LOCAL_RUN",
            "knowledge_version": self.knowledge.version,
            "rounds": self.rounds,
            "golden_size": len(self.GOLDEN),
            "hit_at_3": round(hits / len(self.GOLDEN), 4),
            "cold_average_ms": round(statistics.mean(cold_times), 3),
            "warm_average_ms": round(statistics.mean(warm_times), 3),
            "speedup": round(statistics.mean(cold_times) / max(statistics.mean(warm_times), 0.000001), 2),
            "cache": {"hits": self.knowledge.cache.hits, "misses": self.knowledge.cache.misses},
            "rows": rows,
            "note": "Hit@3仅为6条小型回归集实测，不代表企业全量验收准确率。",
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="检索缓存和 Hit@3 基准")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("benchmark_result.json"))
    args = parser.parse_args()
    result = RetrievalBenchmark(args.rounds).run()
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
