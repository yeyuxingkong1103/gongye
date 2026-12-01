"""RAG 检索评测：Hit@3、分类别指标、成本统计、Badcase 落盘（工单02/03-1/03-2）。"""
from __future__ import annotations

import json
import time

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)


def _normalize(s: str) -> str:
    return (s or "").replace(" ", "").replace("\u3000", "")


def doc_level_hit(evidence: list[dict], gt: dict) -> bool:
    """文档级召回：top-3 中是否出现 ground truth 期望文档（工单02 基线口径）。"""
    exp_doc = gt.get("expected_doc", "")
    if not exp_doc:
        return False
    return any(e.get("source_file") == exp_doc for e in evidence[:3])


def evidence_hit(evidence: list[dict], gt: dict, doc_level: bool = False) -> bool:
    """判定 top-3 证据是否命中 ground truth。

    - doc_level=True（工单02 MVP 基线口径）：只要期望文档进入 top-3 即记命中，
      用于确立「纯向量检索 ~22% 硬性失败」的文档级召回基线（目标 78%±2%）。
    - doc_level=False（默认，工单03-2/05 优化与门禁口径）：同文档 + (章节/关键实体命中)，
      严格度量检索精度，暴露固定分块导致的「同文档错块/表格切碎/安全框脱落」缺陷。
    """
    if doc_level:
        return doc_level_hit(evidence, gt)
    exp_doc = gt.get("expected_doc", "")
    exp_sec = _normalize(gt.get("expected_section", ""))
    exp_sec_core = exp_sec.split("（")[0].split("(")[0] if exp_sec else ""
    key_ents = [_normalize(k) for k in gt.get("key_entities", [])]
    for e in evidence[:3]:
        if e.get("source_file") != exp_doc:
            continue
        sec = _normalize(e.get("section", ""))
        text = _normalize(e.get("text", ""))
        codes = [_normalize(c) for c in e.get("fault_codes", [])]
        if exp_sec and (exp_sec in sec or exp_sec in text or exp_sec_core in sec or exp_sec_core in text):
            return True
        if any(k and (k in text or k in sec or k in codes) for k in key_ents):
            return True
    return False


def first_hit_rank(evidence: list[dict], gt: dict, doc_level: bool = False, top_k: int = 3) -> int | None:
    """返回 top-k 中第一个命中证据的 1-based 排名；未命中返回 None（用于计算 MRR，工单03-2）。"""
    for i, e in enumerate(evidence[:top_k]):
        if evidence_hit([e], gt, doc_level=doc_level):
            return i + 1
    return None


def evaluate(retriever, golden: list[dict], top_k: int = 3,
             write_badcase: bool = True, tag: str = "", doc_level: bool = False) -> dict:
    """对给定 HybridRetriever 跑全量 Golden，返回 Hit@3 指标与明细。

    doc_level=True 时（工单02 MVP 基线）：Hit@3 按文档级召回统计，用于过 78%±2% 基线门；
    同时额外统计 section_hit@3（严格口径）与对应 badcase，透明暴露纯向量检索的三大缺陷。
    """
    t0 = time.perf_counter()
    hits = 0
    section_hits = 0
    by_cat: dict[str, dict] = {}
    badcases = []
    total_tokens = 0
    total_cost = 0.0
    cache_hits = 0
    mrr_sum = 0.0
    per_query: list[dict] = []
    for r in golden:
        res = retriever.retrieve_sync(r["query"], top_k=top_k)
        gt = r.get("ground_truth", {})
        hit = evidence_hit(res.evidence, gt, doc_level=doc_level)
        section_hit = evidence_hit(res.evidence, gt, doc_level=False)
        cat = r.get("category", "unknown")
        by_cat.setdefault(cat, {"total": 0, "hit": 0})
        by_cat[cat]["total"] += 1
        by_cat[cat]["hit"] += int(hit)
        hits += int(hit)
        section_hits += int(section_hit)
        rank = first_hit_rank(res.evidence, gt, doc_level=doc_level, top_k=top_k)
        if rank:
            mrr_sum += 1.0 / rank
        per_query.append({"test_id": r.get("test_id"), "category": cat,
                          "query": r["query"], "rank": rank, "hit": bool(rank)})
        total_tokens += res.estimated_tokens
        total_cost += res.estimated_cost
        if res.cache_hit:
            cache_hits += 1
        # badcase 始终按严格口径（同文档+章节/实体）判定，确保三大缺陷被完整捕获与留痕
        if not section_hit:
            badcases.append({
                "test_id": r.get("test_id"), "category": cat, "query": r["query"],
                "expected_doc": r["ground_truth"].get("expected_doc"),
                "expected_section": r["ground_truth"].get("expected_section"),
                "rewritten_query": res.rewritten_query,
                "top3": [{"src": e.get("source_file"), "section": e.get("section"),
                          "codes": e.get("fault_codes"), "score": e.get("score")} for e in res.evidence[:3]],
                "config": tag,
            })
    n = len(golden)
    report = {
        "tag": tag, "total": n, "hit@3": hits, "hit@3_rate": round(hits / n, 4) if n else 0,
        "doc_level": doc_level,
        "section_hit@3": section_hits,
        "section_hit@3_rate": round(section_hits / n, 4) if n else 0,
        "mrr": round(mrr_sum / n, 4) if n else 0,
        "recall@3": round(hits / n, 4) if n else 0,
        "by_category": {k: {"total": v["total"], "hit": v["hit"],
                            "rate": round(v["hit"] / v["total"], 4)} for k, v in by_cat.items()},
        "avg_evidence_tokens": round(total_tokens / n, 1) if n else 0,
        "total_estimated_cost": round(total_cost, 6),
        "cache_hits": cache_hits,
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "badcase_count": len(badcases),
    }
    if write_badcase and badcases:
        out = settings.kb_dir / f"badcases_{tag or 'eval'}.jsonl"
        with open(out, "w", encoding="utf-8") as f:
            for b in badcases:
                f.write(json.dumps(b, ensure_ascii=False) + "\n")
        report["badcase_file"] = str(out)
    # 逐条明细（工单03-2 要求 Hit@3/Recall@3/MRR 可逐条追溯）
    if per_query:
        pq = settings.kb_dir / f"per_query_{tag or 'eval'}.jsonl"
        with open(pq, "w", encoding="utf-8") as f:
            for p in per_query:
                f.write(json.dumps(p, ensure_ascii=False) + "\n")
        report["per_query_file"] = str(pq)
    # 写评测明细到文档库（工单03-2 要求留痕，便于追溯与质量门禁）
    try:
        from industrial_diag.storage import get_doc_store
        asyncio_run(get_doc_store().insert_one("eval_reports", report))
    except Exception:  # noqa: BLE001
        pass
    return report


def asyncio_run(coro):
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                return ex.submit(asyncio.run, coro).result()
    except RuntimeError:
        pass
    return asyncio.run(coro)
