"""工单02 批量自动化压测脚本：异步遍历 100 条黄金集。

产出：
- data/artifacts/eval_results_raw.json   逐条原始调用日志（Top-3、分数、耗时、Token）
- data/artifacts/eval_pipeline_summary.json 汇总指标（Hit@3、分类、p50/p95、并发加速比）

用法：
    python scripts/eval_pipeline.py [--concurrency 8] [--golden data/golden_qa_v1.jsonl]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "wo02" / "src"))

from mvp_rag import MVPRAG  # noqa: E402

ART = ROOT / "data" / "artifacts"


def _norm(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum() or "一" <= ch <= "鿿").lower()


def judge(res: dict, gt: dict) -> tuple[bool, bool]:
    """返回 (doc级命中, 严格内容级命中)。口径与 wo02/src/eval_mvp.py 一致。"""
    exp_doc = _norm(Path(gt.get("expected_doc", "")).name)
    exp_sec = _norm(gt.get("expected_section", ""))
    ents = [e for e in gt.get("key_entities", []) if len(e) >= 2]
    doc_hit = strict = False
    for c in res["top3"]:
        ok_doc = bool(exp_doc) and exp_doc[:10] in _norm(c["source"])
        if ok_doc:
            doc_hit = True
        ctext = _norm(c["section"] + " " + c["text"])
        if ok_doc and ((exp_sec and exp_sec in ctext)
                       or any(_norm(e) in ctext for e in ents)):
            strict = True
            break
    return doc_hit, strict


def load_golden(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def one(rag: MVPRAG, item: dict, io_ms: float = 0.0) -> dict:
    t0 = time.perf_counter()
    res = rag.answer(item["query"], use_llm=False)
    if io_ms:
        # 模拟真实生成阶段 LLM 网络 I/O；仅用于验证异步并发能力，不是真实模型耗时
        time.sleep(io_ms / 1000)
    latency = (time.perf_counter() - t0) * 1000
    doc_hit, strict = judge(res, item["ground_truth"])
    return {
        "test_id": item["test_id"], "category": item["category"], "query": item["query"],
        "ground_truth": item["ground_truth"],
        "top3": [{k: c[k] for k in ("chunk_id", "source", "section", "score", "chars")}
                 | {"text_head": c["text"][:160]} for c in res["top3"]],
        "hit": doc_hit, "strict_hit": strict,
        "latency_ms": round(latency, 2),
        "usage": res["usage"], "backend": res["backend"],
        "answer_head": res["answer"][:160],
        "data_status": res["data_status"],
    }


def summarize(records: list[dict], wall_seconds: float, concurrency: int,
              serial_seconds: float | None = None) -> dict:
    n = len(records)
    lat = sorted(r["latency_ms"] for r in records)
    hits = sum(r["hit"] for r in records)
    strict = sum(r["strict_hit"] for r in records)
    by_cat: dict[str, dict] = {}
    for r in records:
        c = by_cat.setdefault(r["category"], {"n": 0, "hits": 0, "strict": 0})
        c["n"] += 1
        c["hits"] += int(r["hit"])
        c["strict"] += int(r["strict_hit"])
    for c in by_cat.values():
        c["hit3"] = round(c["hits"] / c["n"], 4)
        c["strict_hits"] = c["strict"]
        c["strict_hit3"] = round(c["strict"] / c["n"], 4)
    tok_in = sum(r["usage"].get("prompt_tokens", 0) for r in records)
    tok_out = sum(r["usage"].get("completion_tokens", 0) for r in records)
    return {
        "dataset_size": n,
        "hits": hits, "hit3": round(hits / n, 4),
        "strict_hits": strict, "strict_hit3": round(strict / n, 4),
        "hard_failure_count": n - hits, "hard_failure_rate": round(1 - hits / n, 4),
        "baseline_target": 0.78, "baseline_delta": round(hits / n - 0.78, 4),
        "baseline_in_band": 0.76 <= hits / n <= 0.80,
        "by_category": by_cat,
        "latency_ms": {
            "mean": round(statistics.mean(lat), 2),
            "p50": round(statistics.median(lat), 2),
            "p95": round(lat[min(len(lat) - 1, int(len(lat) * 0.95))], 2),
            "max": round(max(lat), 2),
        },
        "tokens": {"prompt": tok_in, "completion": tok_out,
                   "total": tok_in + tok_out,
                   "per_query": round((tok_in + tok_out) / n, 1)},
        "async": {
            "concurrency": concurrency,
            "serial_seconds": round(serial_seconds, 3) if serial_seconds else None,
            "async_wall_seconds": round(wall_seconds, 3),
            "speedup": round(serial_seconds / wall_seconds, 2) if serial_seconds else None,
            "note": "检索为同步 CPU 计算，用 asyncio.to_thread 并发；生成走确定性离线路径。",
        },
        "backend": records[0]["backend"] if records else {},
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    }


async def async_run(rag: MVPRAG, items: list[dict], concurrency: int,
                    io_ms: float = 0.0) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)

    async def worker(item: dict) -> dict:
        async with sem:
            return await asyncio.to_thread(one, rag, item, io_ms)

    return await asyncio.gather(*(worker(it) for it in items))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--golden", default=str(ROOT / "data" / "golden_qa_v1.jsonl"))
    ap.add_argument("--simulate-io-ms", type=float, default=12.0,
                    help="每条模拟 LLM 生成 I/O 毫秒；用于验证异步加速，不是真实模型耗时")
    args = ap.parse_args()

    golden_path = Path(args.golden)
    if not golden_path.exists():
        golden_path = ART / "wo02_golden.jsonl"
    items = load_golden(golden_path)
    rag = MVPRAG()

    # ① 纯检索（CPU）串行 vs 异步
    t0 = time.perf_counter()
    serial_records = [one(rag, it, 0) for it in items]
    serial_seconds = time.perf_counter() - t0
    t1 = time.perf_counter()
    pure_records = asyncio.run(async_run(rag, items, args.concurrency, 0))
    pure_wall = time.perf_counter() - t1
    pure = summarize(pure_records, pure_wall, args.concurrency, serial_seconds)
    pure["mode"] = "pure-cpu-hash-retrieval"

    # ② 含模拟生成 I/O 的串行 vs 异步（验证异步并发收益）
    io_ms = args.simulate_io_ms
    t2 = time.perf_counter()
    io_serial_records = [one(rag, it, io_ms) for it in items]
    io_serial_seconds = time.perf_counter() - t2
    t3 = time.perf_counter()
    records = asyncio.run(async_run(rag, items, args.concurrency, io_ms))
    wall = time.perf_counter() - t3

    summary = summarize(records, wall, args.concurrency, io_serial_seconds)
    summary["serial_recheck_hits"] = sum(r["hit"] for r in io_serial_records)
    summary["golden_path"] = str(golden_path)
    summary["rag_stats"] = rag.stats()
    summary["hit_rule"] = ("Hit@3=Top-3 命中 expected_doc（docs 级 Recall@3）；"
                           "strict=同块正文含 expected_section/key_entity")
    summary["async"]["io_simulated_ms"] = io_ms
    summary["async"]["note"] = ("每条在检索后加 io_ms 模拟 LLM 生成网络 I/O，用于验证异步并发；"
                                "纯 CPU hash 检索无 I/O，异步无加速（见 async_pure_cpu）。")
    summary["async_pure_cpu"] = {
        "serial_seconds": round(serial_seconds, 3),
        "async_wall_seconds": round(pure_wall, 3),
        "speedup": pure["async"]["speedup"],
        "note": "纯 CPU 检索受 GIL 限制，线程并发无收益，如实记录。",
    }
    summary["hit3_variants"] = {"io_sim": summary["hit3"], "pure": pure["hit3"]}
    ART.mkdir(parents=True, exist_ok=True)
    (ART / "eval_results_raw.json").write_text(
        json.dumps({"summary": summary, "records": records}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    (ART / "eval_pipeline_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Hit@3={summary['hit3']} ({summary['hits']}/{summary['dataset_size']}) "
          f"strict={summary['strict_hit3']} 失败率={summary['hard_failure_rate']}")
    print(f"分类: {json.dumps(summary['by_category'], ensure_ascii=False)}")
    print(f"p50={summary['latency_ms']['p50']}ms p95={summary['latency_ms']['p95']}ms "
          f"Token/query={summary['tokens']['per_query']}")
    print(f"含模拟I/O({io_ms}ms)：并发={args.concurrency} 串行={io_serial_seconds:.2f}s "
          f"异步={wall:.2f}s 加速={summary['async']['speedup']}x")
    print(f"纯CPU检索：串行={serial_seconds:.2f}s 异步={pure_wall:.2f}s "
          f"加速={pure['async']['speedup']}x（GIL 限制，无收益，如实记录）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
