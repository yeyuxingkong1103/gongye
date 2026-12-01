# -*- coding: utf-8 -*-
"""评测入口：分阶段运行，结果写入 data/eval/*.json。

用法：
    python3 优化/scripts/run_eval.py --stages scada,injection,memory,single,multi,cost,perf
    python3 优化/scripts/run_eval.py --limit 20 --stages single
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "研发" / "src"))

from wo033.agent.runtime import AgentRuntime  # noqa: E402
from wo033.evalkit.injection_eval import run_injection_eval  # noqa: E402
from wo033.evalkit.memory_eval import run_memory_eval  # noqa: E402
from wo033.evalkit.perf_eval import run_perf_eval  # noqa: E402
from wo033.evalkit.runner_eval import (evaluate_cost_groups, evaluate_multi,  # noqa: E402
                                       evaluate_single)
from wo033.evalkit.scada_eval import run_scada_eval  # noqa: E402

LABELS = BASE / "测试" / "golden" / "golden_diag_v1.jsonl"
QUERIES = BASE / "测试" / "golden" / "golden_qa_v1.jsonl"


def load_labels(limit: int = 0):
    rows = [json.loads(line) for line in LABELS.read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows[:limit] if limit else rows


def load_queries():
    return [json.loads(line)["query"] for line in QUERIES.read_text(encoding="utf-8").splitlines()
            if line.strip()]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stages", default="scada,injection,memory,single,multi,cost,perf")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--warmup", type=int, default=30)
    args = parser.parse_args()
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    labels = load_labels(args.limit)
    single_rt = AgentRuntime("single", scada_scenario="err04_overheat")
    print("runtime", json.dumps(single_rt.info(), ensure_ascii=False)[:400], flush=True)

    if "scada" in stages:
        report = await run_scada_eval()
        print("[scada]", json.dumps(report["checks"], ensure_ascii=False), flush=True)
    if "injection" in stages:
        report = await run_injection_eval(single_rt)
        print("[injection]", report["before_defense"]["rate"], "->", report["after_defense"]["rate"], flush=True)
    if "memory" in stages:
        report = await run_memory_eval(single_rt)
        print("[memory]", report["source_type_split_ok"], report["ttl_expired"],
              report["write_first"], flush=True)
    if "single" in stages:
        report = await evaluate_single(single_rt, labels, "none", "single")
        print("[single]", json.dumps(report["aggregate"], ensure_ascii=False)[:500], flush=True)
    if "multi" in stages:
        multi_rt = AgentRuntime("multi", scada_scenario="err04_overheat")
        report = await evaluate_multi(multi_rt, labels, "none")
        print("[multi]", json.dumps(report["aggregate"], ensure_ascii=False)[:500],
              "handoffs", report["handoff_avg"], flush=True)
    if "cost" in stages:
        report = await evaluate_cost_groups(single_rt, labels, warmup=args.warmup)
        print("[cost]", json.dumps(report["groups"], ensure_ascii=False)[:800], flush=True)
    if "perf" in stages:
        report = await run_perf_eval(single_rt, load_queries(), rounds=10)
        print("[perf]", json.dumps(report["rows"], ensure_ascii=False)[:600],
              "cache", report["cache"]["speedup"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
