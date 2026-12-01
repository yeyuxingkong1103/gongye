# -*- coding: utf-8 -*-
"""Golden Set 评测入口：baseline / hybrid / graphrag 单配置运行。

用法：
    python3 scripts/run_eval.py --config baseline
    python3 scripts/run_eval.py --config hybrid --limit 20
    python3 scripts/run_eval.py --config hybrid --cache-experiment

每个配置单独进程运行，避免 Embedding/Reranker 模型重复占用内存。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo032.common.config import CONFIG, load_retrieval_config  # noqa: E402
from wo032.common.docstore import TraceStore  # noqa: E402
from wo032.common.embedding import build_embedder  # noqa: E402
from wo032.common.utils import json_write  # noqa: E402
from wo032.evalkit.evaluator import GoldenEvaluator  # noqa: E402
from wo032.retrieval.service import RAGService  # noqa: E402


async def run_pipeline(config: str, limit: int | None, cache_experiment: bool) -> dict:
    embedder = build_embedder()
    service = RAGService(config, embedder=embedder, trace_store=TraceStore())
    evaluator = GoldenEvaluator(embedder)
    summary = await evaluator.run_pipeline(service, use_cache=False, limit=limit)
    output = {"config": config, "cold": summary}
    if cache_experiment:
        # 有缓存组：先预热（同一批 Query），再复跑统计命中率/时延/Token
        await evaluator.run_pipeline(service, use_cache=True, limit=limit, warm_only=True)
        warm = await evaluator.run_pipeline(service, use_cache=True, limit=limit)
        cold_tokens = summary["tokens_total"]
        warm_tokens = warm["tokens_total"]
        output["cache_experiment"] = {
            "cold_tokens": cold_tokens, "warm_tokens": warm_tokens,
            "token_reduction": round(1 - warm_tokens / cold_tokens, 4) if cold_tokens else 0.0,
            "cold_p50_ms": summary["p50_ms"], "warm_p50_ms": warm["p50_ms"],
            "cold_p95_ms": summary["p95_ms"], "warm_p95_ms": warm["p95_ms"],
            "warm_hit3": warm["hit3"],
            "cache_stats": service.cache.stats(), "rewrite_cache": service.rewriter.cache.stats(),
            "warm": warm,
        }
    service.persist_traces("retrieval_traces")
    service.trace_store.persist_meta()
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="hybrid", choices=["baseline", "hybrid", "graphrag"])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--cache-experiment", action="store_true")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    limit = args.limit or None
    if args.config == "baseline":
        evaluator = GoldenEvaluator(build_embedder())
        output = {"config": "baseline",
                  "cold": evaluator.run_baseline("fixed", top_k=3, limit=limit)}
    else:
        output = asyncio.run(run_pipeline(args.config, limit, args.cache_experiment))
    out_path = Path(args.out) if args.out else CONFIG.EVAL_DIR / f"eval_{args.config}.json"
    json_write(out_path, output)
    cold = output["cold"]
    print(json.dumps({k: cold[k] for k in ("name", "total", "hits", "hit3", "recall3_entity",
                                          "mrr", "p50_ms", "p95_ms", "tokens_total",
                                          "cost_cny", "reranker_status")},
                     ensure_ascii=False))
    if "cache_experiment" in output:
        exp = output["cache_experiment"]
        print(json.dumps({k: exp[k] for k in ("cold_tokens", "warm_tokens", "token_reduction",
                                              "cold_p95_ms", "warm_p95_ms")}, ensure_ascii=False))
    print(f"saved -> {out_path}")


if __name__ == "__main__":
    main()
