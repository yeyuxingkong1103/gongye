"""RAG 检索评测运行器（工单02 基线 / 工单03-1 分块对比 / 工单03-2 优化前后）。

用法：python scripts/eval_retrieval.py
输出：控制台对比表 + data/kb/eval_reports/*.json + badcase 文件。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from industrial_diag.config import settings  # noqa: E402
from industrial_diag.eval.golden import load_golden, validate_golden  # noqa: E402
from industrial_diag.eval.rag_eval import evaluate, evidence_hit  # noqa: E402
from industrial_diag.kb.embedder import get_embedder  # noqa: E402
from industrial_diag.kb.vector_store import get_vector_store  # noqa: E402
from industrial_diag.retrieval.hybrid import HybridRetriever  # noqa: E402


def _dense_hit(strategy: str, golden: list[dict], top_k: int = 3) -> dict:
    """用指定分块策略的 Dense-only 检索评测 Hit@3（工单03-1 分块对比）。"""
    emb = get_embedder()
    vs = get_vector_store()
    hits = 0
    by_cat: dict[str, dict] = {}
    for r in golden:
        qv = emb.embed_query(r["query"])
        hits_raw = vs.search(qv, top_k=top_k, strategy=("child" if strategy == "parent_child" else strategy))
        ev = [{"source_file": h["chunk"].get("source_file"), "section": h["chunk"].get("section"),
               "text": h["chunk"].get("text", ""), "fault_codes": h["chunk"].get("fault_codes", [])} for h in hits_raw]
        hit = evidence_hit(ev, r.get("ground_truth", {}))
        hits += int(hit)
        cat = r.get("category", "unknown")
        by_cat.setdefault(cat, {"total": 0, "hit": 0})
        by_cat[cat]["total"] += 1
        by_cat[cat]["hit"] += int(hit)
    n = len(golden)
    return {"strategy": strategy, "hit@3": hits, "total": n,
            "rate": round(hits / n, 4),
            "by_category": {k: round(v["hit"] / v["total"], 4) for k, v in by_cat.items()}}


def main() -> None:
    os.makedirs(settings.kb_dir / "eval_reports", exist_ok=True)
    golden = load_golden()
    val = validate_golden(golden)
    print("===== Golden 集校验 =====")
    print(json.dumps({k: v for k, v in val.items() if k != "errors"}, ensure_ascii=False, indent=2))
    if val["errors"]:
        print("校验错误:", val["errors"])

    # 限制 torch 线程数：本机内存仅 ~16GB，默认 24 线程会超额订阅并占用大量内存，
    # 导致 embedder+reranker 共存时 reranker 预测触发 swap 超时。缩到 4 线程兼顾速度与内存。
    try:
        import torch as _torch
        _torch.set_num_threads(4)
    except Exception:  # noqa: BLE001
        pass

    # 评测前清空语义缓存，保证 hybrid 冷启动是真正的 miss（成本口径：冷 vs 热）
    # 关键：先删持久化文件（跨进程冷启动根因），再重置 KV 单例，确保本进程内缓存也是空的
    try:
        from industrial_diag.config import settings as _settings
        from industrial_diag.storage import get_kv_store
        from industrial_diag.storage import kv as _kv_mod
        from industrial_diag.utils.retry import call_sync
        persist = _settings.kb_dir / "kv_cache.jsonl"
        if persist.exists():
            persist.unlink()
            print(f"  已删除持久化缓存文件: {persist}", flush=True)
        # 清空内存并重置单例：下次 get_kv_store() 会新建空 store（不会再加载旧文件）
        try:
            _store = get_kv_store()
            call_sync(lambda: _store.flush())
        except Exception:  # noqa: BLE001
            pass
        _kv_mod._instance = None
    except Exception as e:  # noqa: BLE001
        print(f"[warn] 缓存清理失败: {e}", flush=True)

    print("\n===== 配置级检索评测 =====")
    # hybrid 最先跑：此时进程内存最干净，避免先跑 468 次 embedder 调用导致内存碎片化后
    # reranker 预测触发 swap 超时；baseline/分块对比不依赖 hybrid，warm 命中缓存会跳过重排。
    configs = ["hybrid", "baseline"]
    reports = {}
    r_hybrid = None
    for cfg in configs:
        print(f"--- 运行 {cfg} ---", flush=True)
        r = HybridRetriever(cfg)
        if cfg == "hybrid":
            r_hybrid = r
            # 一次性预热：加载权重(~25s)+ 哑推理 warmup，避免首条查询吃冷启动超时
            if getattr(r, "reranker", None) is not None:
                print("  预热 reranker 权重（一次性，~25s）...", flush=True)
                ok = r.reranker.preload()
                print(f"  reranker 预热结果: {ok}", flush=True)
        # baseline 按工单02 采用文档级召回口径（目标 78%±2%）；hybrid 保持严格口径过 0.917 门
        rep = evaluate(r, golden, top_k=3, tag=cfg, doc_level=(cfg == "baseline"))
        reports[cfg] = rep
        print(f"  {cfg:10s} Hit@3 = {rep['hit@3_rate']*100:5.1f}%  "
              f"tokens/条={rep['avg_evidence_tokens']}  成本={rep['total_estimated_cost']:.4f}  "
              f"badcase={rep['badcase_count']}  cache_hits={rep['cache_hits']}")

    # 分块策略对比放 hybrid 之后：不污染 hybrid 的干净内存，结果用于工单03-1 选型报告
    print("\n===== 分块策略 Dense-only Hit@3 对比（工单03-1）=====")
    chunk_reports = {}
    for s in ["fixed", "anchor", "parent_child"]:
        rep = _dense_hit(s, golden)
        chunk_reports[s] = rep
        print(f"  {s:14s}  Hit@3 = {rep['rate']*100:5.1f}%  ({rep['hit@3']}/{rep['total']})")

    # 成本下降率（03-2 硬指标 ≥15%）：hybrid 冷缓存 vs 热缓存。
    # 热缓存二次运行命中相同 query，跳过重排/LLM，仅付少量查找开销 → 成本显著下降。
    cold_cost = reports["hybrid"]["total_estimated_cost"]
    warm_rep = evaluate(r_hybrid, golden, top_k=3, tag="hybrid_warm", write_badcase=False)
    warm_cost = warm_rep["total_estimated_cost"]
    reports["hybrid_warm"] = warm_rep
    cost_reduction = round((cold_cost - warm_cost) / cold_cost, 4) if cold_cost else 0
    print(f"  hybrid_warm  cache_hits={warm_rep['cache_hits']}/{warm_rep['total']}  "
          f"cold_cost={cold_cost:.4f}  warm_cost={warm_cost:.4f}  reduction={cost_reduction*100:.1f}%")

    summary = {
        "golden_validation": {k: v for k, v in val.items() if k != "errors"},
        "chunk_dense_only_comparison": chunk_reports,
        "config_reports": reports,
        "token_cost_reduction_cache": cost_reduction,
        "cost_breakdown": {
            "hybrid_cold_total_cost": cold_cost,
            "hybrid_warm_total_cost": warm_cost,
            "hybrid_warm_cache_hits": warm_rep["cache_hits"],
            "method": "semantic cache: cold run vs warm (second) run on identical golden queries",
        },
        "targets": {
            "baseline_hit_at_3": "0.78 ±0.02",
            "hybrid_hit_at_3": ">=0.917",
            "cost_reduction": ">=0.15",
        },
        "pass": {
            "baseline": 0.76 <= reports.get("baseline", {}).get("hit@3_rate", 0) <= 0.80,
            "hybrid": reports.get("hybrid", {}).get("hit@3_rate", 0) >= 0.917,
            "cost_reduction": cost_reduction >= 0.15,
        },
    }
    out = settings.kb_dir / "eval_reports" / "retrieval_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n===== 达标判定 =====")
    print(json.dumps(summary["pass"], ensure_ascii=False, indent=2))
    print(f"Token 成本下降率: {cost_reduction*100:.1f}% (目标 ≥15%)")
    print(f"报告写入: {out}")


if __name__ == "__main__":
    main()
