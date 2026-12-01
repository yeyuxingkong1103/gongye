"""工单02 正式栈评测：bge-large-zh-v1.5（或 bge-m3）+ Milvus Lite(HNSW/COSINE)。

与 `eval_mvp.py` 的 hash/内存快速基线区分；输出：
    data/artifacts/wo02_eval_official.json
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

from mvp_rag.official import OfficialRAG  # noqa: E402

GOLDEN = DELIVERY / "data" / "golden_qa_v1.jsonl"
OUT = DELIVERY / "data" / "artifacts" / "wo02_eval_official.json"


def _norm(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum() or "一" <= ch <= "鿿").lower()


def judge(top3: list[dict], gt: dict) -> tuple[bool, bool]:
    exp_doc = _norm(Path(gt.get("expected_doc", "")).name)
    exp_sec = _norm(gt.get("expected_section", ""))
    ents = [e for e in gt.get("key_entities", []) if len(e) >= 2]
    doc_hit = strict = False
    for c in top3:
        ok_doc = bool(exp_doc) and exp_doc[:10] in _norm(c["source"])
        if ok_doc:
            doc_hit = True
            ctext = _norm(c.get("section", "") + " " + c.get("text", ""))
            if (exp_sec and exp_sec in ctext) or any(_norm(e) in ctext for e in ents):
                strict = True
                break
    return doc_hit, strict


def main() -> int:
    items = [json.loads(ln) for ln in GOLDEN.read_text(encoding="utf-8").splitlines()
             if ln.strip()]
    t0 = time.perf_counter()
    rag = OfficialRAG()
    load_seconds = round(time.perf_counter() - t0, 2)
    records = []
    latencies = []
    for it in items:
        q = it["query"]
        t1 = time.perf_counter()
        top = rag.retrieve(q, 3)
        ms = round((time.perf_counter() - t1) * 1000, 2)
        latencies.append(ms)
        doc_hit, strict = judge(top, it["ground_truth"])
        records.append({
            "test_id": it["test_id"], "category": it["category"], "query": q,
            "ground_truth": it["ground_truth"],
            "top3": [{k: c.get(k) for k in ("chunk_id", "source", "section", "score",
                                            "chars", "text")} for c in top],
            "hit": doc_hit, "strict_hit": strict, "latency_ms": ms,
            "embedding_tokens": sum(c.get("embedding_tokens", 0) for c in top[:1]),
        })
    n = len(records)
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
        c["strict_hit3"] = round(c["strict"] / c["n"], 4)
    stats = rag.stats()
    s = sorted(latencies)
    summary = {
        "strategy": "bge semantic embedding + Milvus Lite (HNSW, COSINE) + Dense-only Top-3",
        "embedding_model": stats["backend"]["last_backend"],
        "embedding_dim": stats["backend"]["dim"],
        "vector_db": stats["vector_db"],
        "dataset_size": n, "hits": hits, "hit3": round(hits / n, 4),
        "strict_hits": strict, "strict_hit3": round(strict / n, 4),
        "hard_failure_count": n - hits, "hard_failure_rate": round(1 - hits / n, 4),
        "baseline_target": 0.78,
        "baseline_delta": round(hits / n - 0.78, 4),
        "baseline_in_band": 0.76 <= hits / n <= 0.80,
        "hit_rule": "Top-3 命中 expected_doc（docs 级 Recall@3）；strict=同块正文含 expected_section/key_entity",
        "by_category": by_cat,
        "latency_ms": {
            "mean": round(statistics.mean(latencies), 2),
            "p50": round(statistics.median(latencies), 2),
            "p95": round(s[min(len(s) - 1, int(len(s) * 0.95))], 2),
            "max": round(max(latencies), 2),
            "note": "单条 Query 的 bge 编码 + Milvus HNSW 检索",
        },
        "load_seconds": load_seconds,
        "embed_seconds": stats.get("embed_seconds"),
        "reused_index": stats.get("reused_index"),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "records": records,
    }
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"model={stats['backend']['last_backend']} dim={stats['backend']['dim']}")
    print(f"vector_db={stats['vector_db'].get('backend')} index={stats['vector_db'].get('index_type')} "
          f"chunks={stats['vector_db'].get('chunks')} db={stats['vector_db'].get('db_path')}")
    print(f"Hit@3={summary['hit3']} ({hits}/{n}) strict={summary['strict_hit3']} "
          f"in_band={summary['baseline_in_band']}")
    print("by_category:", json.dumps(by_cat, ensure_ascii=False))
    print(f"p50={summary['latency_ms']['p50']}ms p95={summary['latency_ms']['p95']}ms "
          f"load={load_seconds}s embed={stats.get('embed_seconds')}s")
    rag.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
