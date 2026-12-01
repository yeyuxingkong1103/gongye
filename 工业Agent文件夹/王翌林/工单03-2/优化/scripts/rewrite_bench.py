# -*- coding: utf-8 -*-
"""改写并发基准：串行 vs 并发、冷缓存 vs 热缓存（工单03-2 任务1）。"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo032.common.utils import json_write, read_jsonl  # noqa: E402
from wo032.rewrite.rewriter import QueryRewriter  # noqa: E402


def serial_baseline(rewriter: QueryRewriter, queries):
    """串行基线：逐条执行（含模拟 LLM 往返），与并发组同口径。"""
    start = time.perf_counter()
    durations = [asyncio.run(rewriter.rewrite_async(query, trace_id=f"serial-{i}")).elapsed_ms
                 for i, query in enumerate(queries)]
    wall = (time.perf_counter() - start) * 1000
    return {"wall_ms": round(wall, 2), "avg_ms": round(sum(durations) / len(durations), 2)}


def main() -> None:
    queries = [row["query"] for row in read_jsonl(
        ROOT / "测试/data/inputs/golden_qa_v1.jsonl")][:20]
    output = {"queries": len(queries)}
    # 1) 串行（冷缓存）
    cold_rewriter = QueryRewriter()
    output["serial_cold"] = serial_baseline(cold_rewriter, queries)
    # 2) 并发 8（冷缓存）：模拟真实 LLM 往返
    concurrent_rewriter = QueryRewriter()
    concurrent = asyncio.run(concurrent_rewriter.rewrite_batch(
        queries, concurrency=8, simulate_latency=True))
    output["concurrent_cold"] = {k: concurrent[k] for k in
                                 ("wall_ms", "avg_ms", "p50_ms", "p95_ms", "concurrency",
                                  "serial_estimate_ms", "speedup", "llm_tokens_used")}
    # 3) 并发 8（热缓存）
    warm = asyncio.run(concurrent_rewriter.rewrite_batch(
        queries, concurrency=8, simulate_latency=True))
    output["concurrent_warm"] = {k: warm[k] for k in
                                 ("wall_ms", "avg_ms", "p50_ms", "p95_ms",
                                  "serial_estimate_ms", "speedup", "cache_hit_rate",
                                  "llm_tokens_used")}
    output["cache"] = concurrent_rewriter.cache.stats()
    output["dictionary_entries"] = len(concurrent_rewriter.normalizer.entries)
    output["dictionary_check"] = concurrent_rewriter.normalizer.verify_bidirectional()
    output["speedup_serial_vs_concurrent"] = round(
        output["serial_cold"]["wall_ms"] / max(1e-9, concurrent["wall_ms"]), 2)
    output["warm_vs_cold_ratio"] = round(
        warm["wall_ms"] / max(1e-9, concurrent["wall_ms"]), 3)
    output["token_saved_by_cache"] = (output["concurrent_cold"]["llm_tokens_used"]
                                      - output["concurrent_warm"]["llm_tokens_used"])
    json_write(ROOT / "优化/data/eval/rewrite_bench.json", output)
    print(json.dumps(output, ensure_ascii=False)[:900])


if __name__ == "__main__":
    main()
