import asyncio
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import core


def main():
    rows = core.read_jsonl(core.GOLDEN)
    details = []
    for sample in rows:
        variants = {}
        for mode in ("baseline", "hybrid"):
            result = asyncio.run(core.search(sample["query"], mode, False))
            expected = sample["expected_section"]
            retrieved = [item["chunk"]["section"] for item in result["results"]]
            rank = next((i + 1 for i, section in enumerate(retrieved) if expected == section), None)
            variants[mode] = {
                "hit_at_3": rank is not None,
                "reciprocal_rank": 1 / rank if rank else 0,
                "elapsed_ms": result["elapsed_ms"],
                "retrieved": retrieved,
                "cache_hit": result["cache_hit"],
            }
        cached = asyncio.run(core.search(sample["query"], "hybrid", True))
        details.append(
            {
                "test_id": sample["test_id"],
                "query": sample["query"],
                "expected": sample["expected_section"],
                "category": sample["category"],
                **variants,
                "cached_elapsed_ms": cached["elapsed_ms"],
                "cache_hit": cached["cache_hit"],
            }
        )
    metrics = {}
    for mode in ("baseline", "hybrid"):
        times = sorted(d[mode]["elapsed_ms"] for d in details)
        metrics[mode] = {
            "hit_at_3": sum(d[mode]["hit_at_3"] for d in details) / len(details),
            "mrr_at_3": sum(d[mode]["reciprocal_rank"] for d in details) / len(details),
            "p50_ms": statistics.median(times),
            "p95_ms": times[min(len(times) - 1, int(len(times) * 0.95))],
        }
    metrics["cache"] = {
        "hit_rate": sum(d["cache_hit"] for d in details) / len(details),
        "average_elapsed_ms": statistics.mean(d["cached_elapsed_ms"] for d in details),
        "token_savings": None,
        "note": "本地确定性代理未调用LLM；无真实Token账单，不能报告Token成本下降15%。",
    }
    badcases = [
        {
            "badcase_id": "BC-" + d["test_id"],
            "category": "CODE_DRIFT" if d["category"] == "precision_code_or_component" else "CHUNK_BROKEN",
            "query": d["query"],
            "before": d["baseline"],
            "after": d["hybrid"],
            "status": "IMPROVED" if d["hybrid"]["hit_at_3"] else "OPEN",
            "evidence": d["expected"],
        }
        for d in details
        if not d["baseline"]["hit_at_3"]
    ]
    report = {
        "dataset_count": len(rows),
        "metrics": metrics,
        "badcase_count": len(badcases),
        "limitations": [
            "本地词项代理，不是BGE模型结果。",
            "基线固定500字符/重叠50，增强使用锚点块；两者均非真实BGE，不能作为工单02生产基线证明。",
            "测试集为来源摘录生成，存在检索容易度偏高，待专家校订。",
        ],
        "detail": details,
    }
    (ROOT / "reports" / "retrieval_comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    core.RUNTIME.mkdir(parents=True, exist_ok=True)
    (ROOT / "reports" / "baseline_badcase_comparison.jsonl").write_text(
        "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in badcases), encoding="utf-8"
    )
    print(
        json.dumps(
            {"dataset_count": len(rows), "metrics": metrics, "badcases": len(badcases)},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
