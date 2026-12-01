# -*- coding: utf-8 -*-
"""一键构建：索引 → 三配置评测 → 汇总对比 → Badcase 对照。

环境变量：
    WO32_SKIP_EVAL=1     仅建索引与汇总（复用已有评测结果）
    WO32_EVAL_LIMIT=N    小样本调试
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo032.common.config import CONFIG, load_retrieval_config  # noqa: E402
from wo032.common.utils import git_sha, json_write, now_iso  # noqa: E402
from wo032.retrieval.hybrid import HybridRetriever  # noqa: E402


def build_indexes() -> dict:
    stats = {}
    for name in ("baseline", "hybrid"):
        cfg = load_retrieval_config(name)
        retriever = HybridRetriever(cfg)
        retriever.ensure_index()
        retriever.bm25.persist()
        stats[name] = retriever.index_stats()
    return stats


def run_eval(config: str, limit: int | None, cache_experiment: bool = False) -> dict:
    cmd = [sys.executable, str(ROOT / "优化" / "scripts" / "run_eval.py"), "--config", config]
    if limit:
        cmd += ["--limit", str(limit)]
    if cache_experiment:
        cmd.append("--cache-experiment")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "研发" / "src"))
    started = time.perf_counter()
    result = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    elapsed = round(time.perf_counter() - started, 2)
    print((result.stdout or "").strip()[-500:])
    if result.returncode != 0:
        raise RuntimeError(f"评测失败 {config}: {result.stderr[-800:]}")
    return {"config": config, "elapsed_s": elapsed}


def combine() -> dict:
    baseline = json.loads((CONFIG.EVAL_DIR / "eval_baseline.json").read_text(encoding="utf-8"))
    hybrid = json.loads((CONFIG.EVAL_DIR / "eval_hybrid.json").read_text(encoding="utf-8"))
    graphrag_path = CONFIG.EVAL_DIR / "eval_graphrag.json"
    graphrag = json.loads(graphrag_path.read_text(encoding="utf-8")) if graphrag_path.exists() else {}
    b = baseline["cold"]
    h = hybrid["cold"]
    summary = {
        "golden_count": h["total"], "baseline_hit3": b["hit3"], "hybrid_hit3": h["hit3"],
        "delta_hit3": round(h["hit3"] - b["hit3"], 4),
        "baseline_mrr": b["mrr"], "hybrid_mrr": h["mrr"],
        "baseline_recall3": b["recall3_entity"], "hybrid_recall3": h["recall3_entity"],
        "baseline_p50_ms": b["p50_ms"], "baseline_p95_ms": b["p95_ms"],
        "hybrid_p50_ms": h["p50_ms"], "hybrid_p95_ms": h["p95_ms"],
        "hybrid_reranker_status": h["reranker_status"],
        "by_group": {"baseline": b["by_group"], "hybrid": h["by_group"]},
        "channel_latency": h.get("channel_latency", {}),
        "hybrid_failures": h.get("failures", []),
        "baseline_config_version": b.get("config_version", ""),
        "cache_experiment": hybrid.get("cache_experiment", {}),
        "commit_sha": h.get("commit_sha"), "config_version": h.get("config_version"),
        "generated_at": now_iso(),
    }
    if graphrag:
        g = graphrag["cold"]
        summary["graphrag_hit3"] = g["hit3"]
        summary["graphrag_mrr"] = g["mrr"]
        summary["graphrag_p50_ms"] = g["p50_ms"]
        summary["graphrag_p95_ms"] = g["p95_ms"]
        summary["graphrag_config_version"] = g.get("config_version")
        summary["graphrag_reranker_status"] = g["reranker_status"]
    json_write(CONFIG.EVAL_DIR / "retrieval_eval.json", summary)
    return summary


def main() -> None:
    started = time.perf_counter()
    summary = {"started_at": now_iso(), "commit_sha": git_sha(ROOT),
               "configs": {n: load_retrieval_config(n)["config_version"]
                           for n in ("baseline", "hybrid", "graphrag")}}
    summary["index"] = build_indexes()
    limit = int(os.getenv("WO32_EVAL_LIMIT", "0") or 0) or None
    if os.getenv("WO32_SKIP_EVAL") != "1":
        summary["eval_runs"] = [
            run_eval("baseline", limit),
            run_eval("hybrid", limit, cache_experiment=True),
            run_eval("graphrag", limit),
        ]
    summary["comparison"] = combine()
    if os.getenv("WO32_SKIP_BADCASE") != "1":
        env = dict(os.environ, PYTHONPATH=str(ROOT / "研发" / "src"))
        out = subprocess.run([sys.executable, str(ROOT / "优化" / "scripts" / "badcase.py")],
                             cwd=str(ROOT), env=env, capture_output=True, text=True)
        print((out.stdout or "").strip()[-400:])
        summary["badcase"] = json.loads((CONFIG.EVAL_DIR / "badcase_report.json").read_text(
            encoding="utf-8"))["repaired"]
    summary["elapsed_s"] = round(time.perf_counter() - started, 2)
    json_write(CONFIG.EVAL_DIR / "build_summary.json", summary)
    print(json.dumps(summary["comparison"], ensure_ascii=False)[:600])


if __name__ == "__main__":
    main()
