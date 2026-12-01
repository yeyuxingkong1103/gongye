# -*- coding: utf-8 -*-
"""批量自动化压测与缺陷归类脚本。

功能：
  * 一键并发跑完 golden_qa_v1.jsonl 全部样本；
  * 自动计算 Top-3 检索召回率（Hit@3）、耗时分布、Token 消耗；
  * 对失败样本自动归因三大缺陷（CODE_DRIFT / CHUNK_BROKEN / NO_ACTION）；
  * 产出原始调用日志 eval_results_raw.json，失败样本写入 badcases_pool.jsonl。
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from mvp_rag.badcase import BadcaseLogger  # noqa: E402
from mvp_rag.config import Config  # noqa: E402
from mvp_rag.generator import LLMGenerator  # noqa: E402
from mvp_rag.judge import Judge  # noqa: E402
from mvp_rag.pipeline import RAGPipeline  # noqa: E402


def load_golden(path: Path) -> list:
    rows = []
    with Path(path).open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def percentile(values: list, p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    k = (len(values) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


class Evaluator:
    """并发评测器。"""

    def __init__(self, pipeline: RAGPipeline, concurrency: int = 8, use_llm_judge: bool = False,
                 write_badcases: bool = True) -> None:
        self.pipeline = pipeline
        llm = LLMGenerator() if use_llm_judge else None
        self.judge = Judge(use_llm=use_llm_judge, llm=llm)
        self.concurrency = concurrency
        self.write_badcases = write_badcases
        self.badcases = BadcaseLogger()

    def evaluate_one(self, record: dict) -> dict:
        t0 = time.perf_counter()
        try:
            result = self.pipeline.query(record["query"])
            hit, matched, reason = self.judge.match(record, result.hits)
            defect, defect_reason = self.judge.classify(record, result.hits, hit, matched, reason)
            if not hit and self.write_badcases:
                self.badcases.append(
                    query=record["query"],
                    chunks=[h.to_dict() for h in result.hits],
                    answer=result.answer,
                    defect_type=defect,
                    source="eval",
                    extra={
                        "test_id": record.get("test_id"),
                        "category": record.get("category"),
                        "expected_doc": record.get("ground_truth", {}).get("expected_doc"),
                        "matched_entities": matched,
                        "judge_reason": defect_reason,
                        "latency_ms": round(result.latency_ms, 2),
                    },
                )
            row = {
                "test_id": record.get("test_id"),
                "category": record.get("category"),
                "category_group": record.get("category_group"),
                "query": record.get("query"),
                "expected_doc": record.get("ground_truth", {}).get("expected_doc"),
                "hit": hit,
                "matched_entities": matched,
                "match_reason": reason,
                "defect_type": defect,
                "defect_reason": defect_reason,
                "latency_ms": round(result.latency_ms, 2),
                "embed_ms": round(result.embed_ms, 2),
                "search_ms": round(result.search_ms, 2),
                "generate_ms": round(result.generate_ms, 2),
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "answer": result.answer,
                "retrieved_chunks": [
                    {"doc_id": h.doc_id, "section": h.section, "score": round(h.score, 4),
                     "length": h.length, "text": h.text}
                    for h in result.hits
                ],
            }
            if self.judge.use_llm:
                row["llm_judge"] = self.judge.llm_judge(record, result.hits, result.answer)
            return row
        except Exception as exc:
            return {
                "test_id": record.get("test_id"),
                "category": record.get("category"),
                "category_group": record.get("category_group"),
                "query": record.get("query"),
                "hit": False,
                "error": f"{type(exc).__name__}: {exc}",
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

    def run(self, records: list) -> dict:
        started = time.time()
        results = []
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            futures = [pool.submit(self.evaluate_one, r) for r in records]
            for i, fut in enumerate(as_completed(futures), 1):
                results.append(fut.result())
                if i % 10 == 0 or i == len(records):
                    print(f"  进度 {i}/{len(records)}", flush=True)
        results.sort(key=lambda x: str(x.get("test_id")))
        summary = self._summarize(results, time.time() - started)
        return {"meta": {
            "evaluated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "golden_set": str(Config.GOLDEN_SET),
            "concurrency": self.concurrency,
            "judge": "LLM" if self.judge.use_llm else "RULE",
            "embed_model": Config.EMBED_MODEL,
            "top_k": Config.TOP_K,
        }, "summary": summary, "results": results}

    def _summarize(self, results: list, elapsed: float) -> dict:
        n = len(results)
        hits = sum(1 for r in results if r.get("hit"))
        latencies = [r.get("latency_ms", 0) for r in results]
        by_group = {}
        for r in results:
            g = r.get("category_group", "unknown")
            by_group.setdefault(g, {"total": 0, "hit": 0})
            by_group[g]["total"] += 1
            by_group[g]["hit"] += 1 if r.get("hit") else 0
        for g in by_group:
            by_group[g]["hit_rate"] = round(by_group[g]["hit"] / by_group[g]["total"] * 100, 2)
        defects = {}
        for r in results:
            if not r.get("hit") and r.get("defect_type"):
                defects[r["defect_type"]] = defects.get(r["defect_type"], 0) + 1
        hit_rate = hits / n * 100 if n else 0.0
        return {
            "total": n,
            "hits": hits,
            "hit_rate": round(hit_rate, 2),
            "fail_rate": round(100 - hit_rate, 2),
            "baseline_target": "78.0% ± 2.0%",
            "in_target_range": 76.0 <= hit_rate <= 80.0,
            "by_group": by_group,
            "defect_distribution": defects,
            "latency_ms": {
                "avg": round(sum(latencies) / n, 2) if n else 0,
                "p50": round(percentile(latencies, 50), 2),
                "p95": round(percentile(latencies, 95), 2),
                "max": round(max(latencies), 2) if latencies else 0,
            },
            "tokens": {
                "total_in": sum(r.get("tokens_in", 0) for r in results),
                "total_out": sum(r.get("tokens_out", 0) for r in results),
                "avg_in": round(sum(r.get("tokens_in", 0) for r in results) / n, 1) if n else 0,
                "avg_out": round(sum(r.get("tokens_out", 0) for r in results) / n, 1) if n else 0,
            },
            "elapsed_seconds": round(elapsed, 2),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="MVP 黄金测试集批量评测")
    parser.add_argument("--golden", default=str(Config.GOLDEN_SET))
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0 表示全量）")
    parser.add_argument("--use-llm-judge", action="store_true")
    parser.add_argument("--no-badcase", action="store_true")
    parser.add_argument("--output", default=str(Config.EVAL_RESULT))
    args = parser.parse_args()

    records = load_golden(Path(args.golden))
    if args.limit:
        records = records[: args.limit]
    print(f"[eval] 加载 {len(records)} 条样本，并发 {args.concurrency}")

    pipeline = RAGPipeline.load_default()
    evaluator = Evaluator(pipeline, concurrency=args.concurrency,
                          use_llm_judge=args.use_llm_judge, write_badcases=not args.no_badcase)
    report = evaluator.run(records)

    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    s = report["summary"]
    print("\n===== 评测汇总 =====")
    print(f"样本数: {s['total']}  Hit@3: {s['hits']}  命中率: {s['hit_rate']}%  失败率: {s['fail_rate']}%")
    print(f"目标区间: {s['baseline_target']}  是否达标: {s['in_target_range']}")
    print(f"耗时(ms): 平均 {s['latency_ms']['avg']}  P50 {s['latency_ms']['p50']}  P95 {s['latency_ms']['p95']}  Max {s['latency_ms']['max']}")
    print(f"Token: 输入 {s['tokens']['total_in']}  输出 {s['tokens']['total_out']}")
    print(f"缺陷分布: {s['defect_distribution']}")
    for g, v in s["by_group"].items():
        print(f"  - {g}: {v['hit']}/{v['total']} = {v['hit_rate']}%")
    print(f"\n原始日志: {args.output}")
    print(f"Badcase: {Config.BADCASE_POOL}")


if __name__ == "__main__":
    main()
