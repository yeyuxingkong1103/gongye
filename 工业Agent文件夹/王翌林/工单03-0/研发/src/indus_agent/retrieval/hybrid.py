# -*- coding: utf-8 -*-
"""任务2/3/5：工业增强混合检索编排（Dense + BM25 + RRF + Reranker）。

链路：Query 改写/注入过滤 → Dense 与 BM25 并发召回 Top-20 → RRF 融合去重
→ Reranker 精排 → Child→Parent 上下文补全 → Top-3。
全流程记录 p50/p95、Token 成本、缓存命中与配置版本，支持与工单02基线对比。
"""
from __future__ import annotations

import hashlib
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.embedding import BaseEmbedder, build_embedder
from ..common.storage import TTLCache
from ..knowledge.indexer import VectorIndex
from .bm25 import BM25Index
from .fusion import dedupe_by_section, rrf_fuse
from .jargon import JargonMapper
from .reranker import RerankerService, RuleReranker


class HybridRetriever:
    """工业增强 RAG 检索器。"""

    def __init__(self, strategy: str = "anchor", embedder: Optional[BaseEmbedder] = None,
                 cache: Optional[TTLCache] = None) -> None:
        self.strategy = strategy
        self.embedder = embedder or build_embedder()
        if hasattr(self.embedder, "warmup"):
            self.embedder.warmup()
        npz = CONFIG.INDEX_DIR / f"vectors_{strategy}.npz"
        self.index = VectorIndex(collection=f"indus_{strategy}").load(npz)
        self.chunks = list(self.index.payloads)
        try:
            manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
            self.doc_paths = {a["doc_id"]: a["path"] for a in manifest["assets"]}
        except Exception:
            self.doc_paths = {}
        for c in self.chunks:
            c["doc_path"] = self.doc_paths.get(c.get("doc_id"), c.get("doc_id"))
        self.bm25 = BM25Index().build(self.chunks)
        self.parent_map = {c["chunk_id"]: c for c in self.chunks if c.get("level") == "parent"}
        self.jargon = JargonMapper()
        self.cache = cache or TTLCache()
        self.reranker = RerankerService()
        if isinstance(self.reranker.reranker, RuleReranker):
            self.reranker.reranker.idf = self.bm25.idf   # 规则精排复用语料 IDF

    # ---------------- 单路召回 ----------------
    def dense_search(self, query: str, top_k: int = CONFIG.DENSE_TOP_K) -> List[Dict]:
        vec = self.embedder.encode_one(query, is_query=True)
        return self.index.search(vec, top_k=top_k)

    def bm25_search(self, query: str, top_k: int = CONFIG.BM25_TOP_K) -> List[Dict]:
        return [h.to_dict() | {"payload": h.payload} for h in self.bm25.search(query, top_k)]

    # ---------------- 主检索 ----------------
    def search(self, query: str, top_k: int = CONFIG.FINAL_TOP_K, mode: str = "hybrid",
               use_cache: bool = True, force_rerank_fail: bool = False) -> Dict:
        key = hashlib.sha1(f"{mode}|{top_k}|{query}".encode("utf-8")).hexdigest()
        if use_cache:
            cached = self.cache.get(key, CONFIG.config_version())
            if cached:
                cached["cache_hit"] = True
                return cached
        t0 = time.perf_counter()
        rewrite = self.jargon.rewrite_cached(query)
        t_rewrite = time.perf_counter()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_dense = pool.submit(self.dense_search, rewrite.normalized, CONFIG.DENSE_TOP_K)
            f_bm25 = pool.submit(self.bm25_search, rewrite.normalized, CONFIG.BM25_TOP_K)
            dense = f_dense.result()
            bm25 = f_bm25.result()
        t_recall = time.perf_counter()

        route_stats = {"dense_ms": round((t_recall - t_rewrite) * 1000, 2),
                       "bm25_ms": None, "parallel_saving_ms": None}
        fused = rrf_fuse(dense, bm25, CONFIG.RRF_K)
        deduped = dedupe_by_section(fused, 1)

        rerank = None
        if mode == "hybrid":
            candidates = deduped[:CONFIG.RERANK_CANDIDATES]
            for cand in candidates:
                payload = cand.setdefault("payload", {})
                payload["doc_path"] = payload.get("doc_path") or self.doc_paths.get(payload.get("doc_id"))
            # 精排使用用户原始查询（查询扩展只用于召回，避免扩展标题带偏排序）
            rerank = self.reranker.rerank(query, candidates, CONFIG.RERANK_CANDIDATES,
                                          force_fail=force_rerank_fail)
            final = self._doc_diverse(rerank.items, top_k)
        elif mode == "rrf":
            final = self._doc_diverse(deduped, top_k)
        elif mode == "dense":
            final = self._doc_diverse(
                [{"chunk_id": d["chunk_id"], "payload": d, "dense_score": d.get("score"),
                  "rrf_score": 0.0} for d in dense], top_k)
        elif mode == "bm25":
            final = self._doc_diverse(
                [{"chunk_id": d["chunk_id"], "payload": d["payload"], "bm25_score": d.get("score"),
                  "rrf_score": 0.0} for d in bm25], top_k)
        else:
            raise ValueError(f"未知检索模式：{mode}")

        expanded = [self._expand_parent(h) for h in final]
        t_end = time.perf_counter()
        result = {
            "query": query, "rewrite": rewrite.to_dict(), "mode": mode,
            "top3": expanded,
            "routes": {"dense_count": len(dense), "bm25_count": len(bm25),
                       "rrf_count": len(fused), "dense_top": dense[:3], "bm25_top": bm25[:3]},
            "reranker": rerank.to_dict() if rerank else {"status": "not_used"},
            "timing_ms": {
                "rewrite": round((t_rewrite - t0) * 1000, 2),
                "recall_parallel": round((t_recall - t_rewrite) * 1000, 2),
                "rerank": round((t_end - t_recall) * 1000, 2),
                "total": round((t_end - t0) * 1000, 2),
            },
            "embed_tokens": sum(max(1, len(t) // 2) for t in [rewrite.normalized]),
            "config_version": CONFIG.config_version(),
            "cache_hit": False,
        }
        if use_cache:
            cacheable = json.loads(json.dumps(result, ensure_ascii=False, default=str))
            self.cache.set(key, cacheable, CONFIG.config_version(),
                           saved_tokens=result["embed_tokens"])
        return result

    def _doc_diverse(self, candidates: List[Dict], top_k: int) -> List[Dict]:
        """文档级多样性：同一文档只保留最高分片段，避免 Top-3 被单文档占满。"""
        seen, out = set(), []
        for cand in candidates:
            p = cand.get("payload", cand)
            key = p.get("doc_path") or p.get("doc_id") or cand.get("chunk_id")
            if key in seen:
                continue
            seen.add(key)
            out.append(cand)
            if len(out) >= top_k:
                break
        return out

    def _expand_parent(self, hit: Dict) -> Dict:
        """Child 命中时补全 Parent 上下文；保留原始 chunk_id 与分值。"""
        p = dict(hit.get("payload") or {})
        out = {"chunk_id": hit.get("chunk_id"), "doc_id": p.get("doc_id"),
               "doc_path": p.get("doc_path") or self.doc_paths.get(p.get("doc_id")),
               "section": p.get("section"),
               "text": p.get("text", ""),
               "fault_codes": p.get("fault_codes", []), "components": p.get("components", []),
               "spares": p.get("spares", []), "memory_type": p.get("memory_type"),
               "entity_id": p.get("entity_id"), "level": p.get("level"),
               "score": round(float(hit.get("rerank_score") or hit.get("rrf_score") or 0), 4),
               "parent_expanded": False}
        pid = p.get("parent_id")
        if pid and pid in self.parent_map:
            parent = self.parent_map[pid]
            out["text"] = parent["text"]
            out["section"] = parent["section"]
            out["parent_expanded"] = True
        return out

    # ---------------- 评测 ----------------
    @staticmethod
    def judge(record: Dict, hits: List[Dict]) -> Dict:
        gt = record.get("ground_truth", {})
        expected = gt.get("expected_doc", "")
        acceptable = set(gt.get("acceptable_docs") or [expected])
        entities = gt.get("key_entities", [])
        threshold = int(record.get("match_threshold", 2))
        best, best_hit_doc = [], None
        for h in hits:
            doc = h.get("doc_path") or h.get("doc_id")
            if doc not in acceptable:
                continue
            text = (h.get("text", "") + " " + (h.get("section") or "")).replace(" ", "").lower()
            matched = [e for e in entities if e.replace(" ", "").lower() in text]
            if len(matched) > len(best):
                best, best_hit_doc = matched, h
        hit = len(best) >= threshold
        return {"hit": hit, "matched": best, "doc": (best_hit_doc or {}).get("doc_path"),
                "doc_id": (best_hit_doc or {}).get("doc_id"),
                "reason": f"命中实体 {len(best)}/{len(entities)}（阈值 {threshold}）" if best_hit_doc
                else f"Top-3 未召回期望文档 {expected}"}

    def evaluate(self, records: List[Dict], mode: str = "hybrid", limit: Optional[int] = None) -> Dict:
        rows, ranks, latencies = [], [], []
        for rec in records[:limit] if limit else records:
            res = self.search(rec["query"], mode=mode)
            hits = res["top3"]
            judged = self.judge(rec, hits)
            rank = next((i + 1 for i, h in enumerate(hits) if self.judge(rec, [h])["hit"]), None)
            ranks.append(rank or 0)
            latencies.append(res["timing_ms"]["total"])
            rows.append({"test_id": rec.get("test_id"), "query": rec["query"],
                         "category_group": rec.get("category_group"), "hit": judged["hit"],
                         "rank": rank, "judge": judged, "top3": [
                             {"doc_id": h["doc_id"], "section": h["section"], "score": h["score"]}
                             for h in hits], "latency_ms": res["timing_ms"]["total"]})
        total = len(rows)
        hits = sum(1 for r in rows if r["hit"])
        mrr = sum(1.0 / r for r in ranks if r) / max(1, total)
        lat_sorted = sorted(latencies)
        return {
            "mode": mode, "count": total, "hit3": round(hits / max(1, total), 4),
            "hits": hits, "mrr": round(mrr, 4),
            "p50_ms": round(statistics.median(lat_sorted), 2) if lat_sorted else 0,
            "p95_ms": round(lat_sorted[int(0.95 * (len(lat_sorted) - 1))], 2) if lat_sorted else 0,
            "details": rows,
        }
