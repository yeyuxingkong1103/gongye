"""工单03-2 任务5：黄金集评测、Dense-only 基线对比、Token 成本对比、Badcase 复测。

评测口径与 wo02/src/eval_mvp.py 一致（Top-3 的 section/doc/实体词与 ground_truth 匹配），
分母为 100 条黄金集，MOCK 条目标注如实保留。严禁编造 91.7%。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wo02" / "src"))
from common.config import HIT3_TARGET
from common.retrieval import cosine, fixed_chunks, hash_embed, load_docs
from slang import CONFIG_VERSION as REWRITE_VERSION, REDIS, rewrite_batch
from hybrid import (INDEX_VERSION, Index, LATENCY_SAMPLES, get_index,
                    percentile, retrieve_async, serial_vs_concurrent)

DELIVERY = Path(__file__).resolve().parents[2]
GOLDEN = DELIVERY / "data" / "artifacts" / "wo02_golden.jsonl"
BADCASES = DELIVERY / "data" / "artifacts" / "wo02_badcases.json"
ARTIFACTS = Path(__file__).resolve().parents[1] / "data" / "artifacts"
ARTIFACTS.mkdir(parents=True, exist_ok=True)


def _git_commit() -> str:
    """结果与配置绑定同一 Commit：环境变量 GIT_COMMIT 优先，未初始化时标 local-pre-git。"""
    return os.environ.get("GIT_COMMIT", "local-pre-git")


def load_golden() -> list[dict]:
    if GOLDEN.exists():
        return [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    from golden import build_golden
    g = build_golden()
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in g), encoding="utf-8")
    return g


def load_badcases() -> list[dict]:
    if BADCASES.exists():
        return json.loads(BADCASES.read_text(encoding="utf-8"))
    from golden import badcases
    return badcases()


def _norm(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum() or "\u4e00" <= ch <= "\u9fff").lower()


def hit_info(top: list[dict], gt: dict) -> tuple[bool, int]:
    """与 wo02 相同的命中口径：Top3 的 section/doc 命中期望，或含关键实体。"""
    exp_sec = _norm(gt.get("expected_section", ""))
    exp_doc = _norm(Path(gt.get("expected_doc", "")).name)
    for rank, item in enumerate(top, 1):
        ctext = _norm(str(item.get("section", "")) + " " + str(item.get("doc", "")))
        if exp_sec and exp_sec[:8] in ctext:
            return True, rank
        if exp_doc and exp_doc[:8] in ctext:
            return True, rank
        if any(_norm(e) in ctext for e in gt.get("key_entities", []) if len(e) >= 2):
            return True, rank
    return False, 0


def entity_recall(top: list[dict], gt: dict) -> float:
    ents = [e for e in gt.get("key_entities", []) if len(e) >= 2]
    if not ents:
        return 0.0
    hay = _norm(" ".join(str(t.get("section", "")) + " " + str(t.get("text", ""))
                         for t in top))
    return sum(1 for e in ents if _norm(e) in hay) / len(ents)


def dense_baseline(golden: list[dict], chunks=None) -> dict:
    """wo02 Dense-only 基线：固定切块 + hash 向量 Top3，预计算向量避免重复开销。"""
    if chunks is None:
        chunks = []
        for d in load_docs():
            chunks += fixed_chunks(d["text"], d["doc"])
    vecs = [hash_embed(c.text) for c in chunks]
    out = {}
    for item in golden:
        qv = hash_embed(item["query"])
        pairs = sorted(zip(chunks, vecs), key=lambda cv: -cosine(qv, cv[1]))[:3]
        top = [{"section": c.section, "doc": c.doc, "text": c.text,
                "score": round(cosine(qv, v), 6)} for c, v in pairs]
        out[item["test_id"]] = top
    return out


async def _enhanced_batch(golden: list[dict], index: Index) -> dict[str, dict]:
    results = await asyncio.gather(*[retrieve_async(x["query"], index=index) for x in golden])
    return {item["test_id"]: r for item, r in zip(golden, results)}


async def _sample_latency(golden: list[dict], index: Index) -> None:
    """逐条测量双路并发时延，避免批量并发排队造成的统计偏差。"""
    from hybrid import dual_retrieve
    for item in golden:
        await dual_retrieve(item["query"], index)


def evaluate(golden: list[dict] | None = None, write: bool = True) -> dict:
    g = golden or load_golden()
    idx = get_index()
    # jieba 首次加载词典约 1s：先预热，避免冷启动污染时延样本
    from graph import _tokens
    _tokens("预热")
    LATENCY_SAMPLES.clear()
    base = dense_baseline(g)
    enhanced = asyncio.run(_enhanced_batch(g, idx))
    # p50/p95 取单请求串行样本：100 路并发批处理的排队效应不代表单请求时延
    from hybrid import dual_retrieve
    LATENCY_SAMPLES.clear()
    asyncio.run(_sample_latency(g[:30], idx))

    records = []
    for item in g:
        tid, gt = item["test_id"], item["ground_truth"]
        bt, et = base[tid], enhanced[tid]["top3"]
        bh, br = hit_info(bt, gt)
        eh, er = hit_info(et, gt)
        records.append({
            "test_id": tid, "category": item["category"], "query": item["query"],
            "data_status": gt.get("data_status"),
            "baseline_top3": [{"section": t["section"], "doc": t["doc"], "score": t["score"]} for t in bt],
            "enhanced_top3": [{"section": t["section"], "doc": t["doc"],
                               "score": t["score"], "rerank_score": t["rerank_score"]} for t in et],
            "baseline_hit": bh, "enhanced_hit": eh,
            "baseline_rank": br, "enhanced_rank": er,
            "baseline_entity_recall": round(entity_recall(bt, gt), 4),
            "enhanced_entity_recall": round(entity_recall(et, gt), 4),
            "reranker_status": enhanced[tid]["reranker_status"],
            "graph_status": enhanced[tid]["graph"]["status"],
            "cache": enhanced[tid]["cache"],
        })

    n = len(records)
    bh = sum(r["baseline_hit"] for r in records)
    eh = sum(r["enhanced_hit"] for r in records)
    b_mrr = sum(1 / r["baseline_rank"] if r["baseline_rank"] else 0 for r in records) / max(1, n)
    e_mrr = sum(1 / r["enhanced_rank"] if r["enhanced_rank"] else 0 for r in records) / max(1, n)
    b_rec = sum(r["baseline_entity_recall"] for r in records) / max(1, n)
    e_rec = sum(r["enhanced_entity_recall"] for r in records) / max(1, n)
    mock_n = sum(1 for r in records if r["data_status"] == "MOCK")
    result = {
        "dataset_size": n, "mock_count": mock_n,
        "hit_metric": "Top3 的 section/doc 命中 expected，或含 key_entity（与 wo02 同口径）",
        "recall_metric": "Top3 覆盖 ground_truth.key_entities 比例的宏平均",
        "mrr_metric": "首次命中名次倒数均值，未命中记0",
        "baseline": {"strategy": "fixed_chunks(500/50)+dense-only hash embedding",
                     "hit3": round(bh / max(1, n), 4), "hits": bh,
                     "recall3": round(b_rec, 4), "mrr": round(b_mrr, 4)},
        "enhanced": {"strategy": "slang+dual(dense/BM25)+RRF+Reranker+GraphRAG(anchor chunks)",
                     "hit3": round(eh / max(1, n), 4), "hits": eh,
                     "recall3": round(e_rec, 4), "mrr": round(e_mrr, 4)},
        "hit3_delta": round((eh - bh) / max(1, n), 4),
        "target": HIT3_TARGET,
        "target_met": eh / max(1, n) >= HIT3_TARGET,
        "latency_ms": {"samples": len(LATENCY_SAMPLES),
                       "p50": percentile(LATENCY_SAMPLES, 0.5),
                       "p95": percentile(LATENCY_SAMPLES, 0.95),
                       "note": "30条单请求逐条测双路并发时延；已预热jieba，排除100路批处理排队效应"},
        "config_version": {"index": INDEX_VERSION, "rewrite": REWRITE_VERSION},
        "git_commit": _git_commit(),
        "embedding_note": "hash 字符向量为降级 embedding，非 bge-large-zh（本机无本地模型）",
        "records": records,
    }
    if write:
        p = ARTIFACTS / "wo03-2_compare.json"
        p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


async def token_cost(queries: list[str]) -> dict:
    """有/无缓存两组：同一工作负载（每条提问2次）改写 Token 与耗时对比。"""
    workload = list(queries) + list(queries)
    REDIS.clear()
    t0 = time.perf_counter()
    no_cache = await rewrite_batch(workload, use_cache=False)
    t_no = (time.perf_counter() - t0) * 1000
    REDIS.clear()
    # 同一工作负载：首次提问未命中、重复提问命中，贴近真实技师反复提问
    t0 = time.perf_counter()
    with_cache = await rewrite_batch(workload, use_cache=True)
    t_cache = (time.perf_counter() - t0) * 1000
    t0 = no_cache["tokens"]
    c = with_cache["tokens"]
    return {
        "workload_calls": len(workload),
        "no_cache": {"tokens": t0, "estimated_cost_cny": round(t0 * 0.001 / 1000, 6),
                     "elapsed_ms": round(t_no, 2)},
        "with_cache": {"tokens": c, "estimated_cost_cny": round(c * 0.001 / 1000, 6),
                       "elapsed_ms": round(t_cache, 2),
                       "cache_hit_rate": with_cache["cache_hit_rate"]},
        "token_reduction": round((t0 - c) / max(1, t0), 4),
        "saved_tokens": max(0, t0 - c),
        "note": "Token 为确定性估算（评测不调用 LLM）；成本按输入0.001元/千token粗算，非真实账单",
    }


def badcase_recheck(write: bool = True) -> dict:
    """工单02 的 22 条 Badcase 逐条复测，记录修复前/后证据。"""
    cases = load_badcases()
    idx = get_index()
    gold = load_golden()
    base_map = {item["query"]: top for item, top in zip(gold, dense_baseline(gold).values())}
    out = []
    for bc in cases:
        q = bc["query"]
        gt = {"expected_section": bc.get("evidence", {}).get("section", ""),
              "expected_doc": "故障库/50个故障案例库.md",
              "key_entities": re.findall(r"[A-Z]{2,}\d+|[\u4e00-\u9fff]{2,4}", q)[:6]}
        r = asyncio.run(retrieve_async(q, index=idx))
        bt = base_map.get(q, [])
        bh, _ = hit_info(bt, gt)
        eh, _ = hit_info(r["top3"], gt)
        out.append({"badcase_id": bc["badcase_id"], "defect_type": bc["defect_type"],
                    "query": q, "before_top3": [t["section"] for t in bt],
                    "after_top3": [t["section"] for t in r["top3"]],
                    "before_hit": bh, "after_hit": eh,
                    "fixed": bool(eh and not bh),
                    "reranker_status": r["reranker_status"],
                    "evidence": bc.get("evidence", {})})
    res = {"total": len(out), "fixed": sum(x["fixed"] for x in out), "items": out}
    if write:
        (ARTIFACTS / "wo03-2_badcase_recheck.json").write_text(
            json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def analysis(write: bool = True) -> dict:
    """检索优化分析报告：指标、并发、缓存、降级与逐分类归因。"""
    result = evaluate(write=write)
    cost = asyncio.run(token_cost([x["query"] for x in load_golden()]))
    recs = result["records"]
    by_cat = {}
    for cat in sorted({r["category"] for r in recs}):
        sub = [r for r in recs if r["category"] == cat]
        by_cat[cat] = {"n": len(sub),
                       "baseline_hit3": round(sum(r["baseline_hit"] for r in sub) / len(sub), 4),
                       "enhanced_hit3": round(sum(r["enhanced_hit"] for r in sub) / len(sub), 4)}
    idx = get_index()
    sc = serial_vs_concurrent("电机启动即跳闸，怎么排查处理？", idx)
    report = {
        "hit3": {"baseline": result["baseline"]["hit3"], "enhanced": result["enhanced"]["hit3"],
                 "target": result["target"], "target_met": result["target_met"]},
        "recall3": {"baseline": result["baseline"]["recall3"], "enhanced": result["enhanced"]["recall3"]},
        "mrr": {"baseline": result["baseline"]["mrr"], "enhanced": result["enhanced"]["mrr"]},
        "latency_ms": result["latency_ms"], "serial_vs_concurrent": sc,
        "config_version": result["config_version"], "git_commit": _git_commit(),
        "token_cost": cost, "by_category": by_cat,
        "degradations": [
            "hash字符向量替代bge-large-zh（本机无Ollama/本地embedding模型）",
            "Neo4j未启动：内存图代替，关系路径与来源保留",
            "Reranker为确定性打分模拟；超时/重试/fallback路径已实测",
            "Redis为字典模拟（TTL/配置版本失效已实测），非真实Redis服务",
            "MongoDB/Milvus/Qdrant未接入：评测明细落本地JSON，配置版本键模拟失效",
            "DeepSeek未用于评测（慢且抖动）；改写为确定性实现，Token仅估算",
        ],
    }
    if write:
        (ARTIFACTS / "wo03-2_analysis.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    r = analysis()
    print(json.dumps({k: r[k] for k in ("hit3", "recall3", "mrr", "latency_ms",
                                        "serial_vs_concurrent", "token_cost")},
                     ensure_ascii=False, indent=2))
