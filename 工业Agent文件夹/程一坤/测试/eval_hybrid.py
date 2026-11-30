# -*- coding: utf-8 -*-
"""混合检索全量评测 与 Badcase 修复对照

对比对象：
  baseline —— Dense-only Top-3（mvp_index，77.0% Hit@3 基线）；
  hybrid —— 本引擎（改写+双路+RRF+精排+图谱+短码保护）。
指标：Hit@3 / Recall@3 / MRR + 分维度（短码/多表/应急）+ 缓存命中与 Token 成本对比
     + Badcase "修复前/修复后"逐条对照（留痕 → 测试/badcase_fix_log.jsonl）。
"""
import asyncio
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "研发"))
from mvp_config import PROJECT_ROOT, TEST_DIR
from rgr_hybrid import retrieve, bench, RETRIEVAL_CONFIG_VERSION
from rgr_query_rewriter import rewrite_batch

GOLDEN_PATH = os.path.join(TEST_DIR, "黄金测试集.jsonl")
BASE_INDEX = os.path.join(PROJECT_ROOT, "研发", "mvp_index") # 固定切块基线索引
REPORT_MD = os.path.join(TEST_DIR, "检索优化分析报告.md")
FIX_LOG = os.path.join(TEST_DIR, "badcase_fix_log.jsonl")

CATEGORY_KEYS = {"短码": ["CODE_DRIFT", "短码"], "多表": ["多表"], "应急": ["应急"]}


def load_golden():
    return [json.loads(l) for l in open(GOLDEN_PATH, encoding="utf-8")]


class BaselineRT:
    """固定切块基线检索器（原样复用 Dense-only 口径，保证对比公平）"""

    def __init__(self):
        meta = json.load(open(os.path.join(BASE_INDEX, "index.meta.json"), encoding="utf-8"))
        self.vecs = np.load(os.path.join(BASE_INDEX, "vectors.npy"))
        self.chunks = [json.loads(l) for l in
                       open(os.path.join(BASE_INDEX, "chunks.jsonl"), encoding="utf-8")]
        self.model = meta["model"]
        from mvp_ingest import Embedder
        self.emb = Embedder()

    def search(self, q, k=3):
        qv = self.emb.encode(["为这个句子生成表示以用于检索相关文章：" + q])
        qv = qv / np.maximum(np.linalg.norm(qv, axis=1, keepdims=True), 1e-9)
        sims = self.vecs @ qv[0]
        idx = np.argsort(-sims)[:k]
        return [{"doc": self.chunks[i]["doc"], "score": float(sims[i])} for i in idx]


def category_of(s):
    """样本维度归类（与评测口径一致）"""
    blob = s["category"] + s["query"]
    for cat, keys in CATEGORY_KEYS.items():
        if any(k.lower() in blob.lower() for k in keys):
            return cat
    return "常规"


def eval_baseline(golden, rt):
    """基线全量评测：Hit@3 / MRR（供对比与 Badcase 修复前留证）"""
    hits, mrr, misses = 0, 0.0, []
    for s in golden:
        res = rt.search(s["query"])
        docs = [r["doc"] for r in res]
        if s["expected_doc"] in docs:
            hits += 1
            mrr += 1.0 / (docs.index(s["expected_doc"]) + 1)
        else:
            misses.append(s)
    n = len(golden)
    return {"hit3": hits, "hit3_rate": round(hits / n * 100, 1), "mrr": round(mrr / n, 3), "miss": misses}


async def eval_hybrid(golden, first_run=False):
    """混合检索全量评测（异步批量，含缓存命中统计）"""
    # ① 批量异步改写（异步加速比统计，工单任务1 锚点）
    rw_results, rw_stats = await rewrite_batch([s["query"] for s in golden])
    hits, mrr, misses = 0, 0.0, []
    lat = []
    cache_hits = 0
    emb_tokens = 0
    for s, rw in zip(golden, rw_results):
        t0 = time.time()
        out = await retrieve(s["query"]) # 走完整混合链路
        lat.append(int((time.time() - t0) * 1000))
        cache_hits += int(out["meta"]["cache_hit"])
        emb_tokens += out["meta"]["emb_tokens"]
        docs = [r["doc"] for r in out["results"]]
        if s["expected_doc"] in docs:
            hits += 1
            mrr += 1.0 / (docs.index(s["expected_doc"]) + 1)
        else:
            misses.append({"test_id": s["test_id"], "query": s["query"], "expected": s["expected_doc"],
                           "got": docs[:3]})
    n = len(golden)
    # 二次同题评测 → 命中缓存（成本对比口径）
    t0 = time.time()
    for s in golden[:20]:
        await retrieve(s["query"])
    warm_ms = int((time.time() - t0) / 20 * 1000)
    return {"hit3": hits, "hit3_rate": round(hits / n * 100, 1), "mrr": round(mrr / n, 3),
            "miss": misses, "lat": lat, "cache_hits": cache_hits, "emb_tokens": emb_tokens,
            "warm_avg_ms": warm_ms, "rw_stats": rw_stats}


def dim_breakdown(golden, miss_set):
    """分维度命中率（短码/多表/应急/常规），定位残余缺陷分布"""
    out = {}
    for cat in ["短码", "多表", "应急", "常规"]:
        ids = {s["test_id"] for s in golden if category_of(s) == cat}
        n = len(ids)
        bad = len(ids & {m["test_id"] for m in miss_set})
        out[cat] = {"n": n, "miss": bad, "rate": round((n - bad) / n * 100, 1) if n else None}
    return out


async def main():
    golden = load_golden()
    print(f"[评测] 黄金集 {len(golden)} 条；配置版本 {RETRIEVAL_CONFIG_VERSION}")
    base = eval_baseline(golden, BaselineRT()) # ① 基线（修复前）
    hyb = await eval_hybrid(golden) # ② 混合检索（修复后）
    bench_stats = await bench([s["query"] for s in golden[:30]]) # ③ 双路并发 p50/p95
    # ---- Badcase 修复对照：修复前未命中 → 修复后状态逐条留痕 ----
    fixed_ids = {m["test_id"] for m in base["miss"]} - {m["test_id"] for m in hyb["miss"]}
    with open(FIX_LOG, "w", encoding="utf-8") as f:
        for m in base["miss"]: # 修复前 26→23 条 badcase 全量对照
            fixed = m["test_id"] in fixed_ids
            f.write(json.dumps({"test_id": m["test_id"], "query": m["query"],
                                "before": m.get("got", "miss"), "fixed": fixed,
                                "config": RETRIEVAL_CONFIG_VERSION}, ensure_ascii=False) + "\n")
    base_dims = dim_breakdown(golden, base["miss"])
    hyb_dims = dim_breakdown(golden, hyb["miss"])
    # ---- 报告 ----
    md = ["# 检索优化分析报告", "",
          f"- 评测集：{len(golden)} 条（同）；配置版本 {RETRIEVAL_CONFIG_VERSION}",
          f"- 双路并发时延：p50={bench_stats['p50_ms']}ms p95={bench_stats['p95_ms']}ms",
          f"- Query 改写：并发加速比 x{hyb['rw_stats']['speedup']}，词典命中率 {hyb['rw_stats']['dict_hit_rate']}%",
          f"- 缓存：冷跑命中 {hyb['cache_hits']} 次，热跑均耗时 {hyb['warm_avg_ms']}ms，Embedding Token {hyb['emb_tokens']}",
          "", "| 指标 | 基线(Dense-only) | 混合检索 | 变化 |", "|---|---|---|---|",
          f"| Hit@3 | {base['hit3_rate']}% | **{hyb['hit3_rate']}%** | {'+' if hyb['hit3_rate']>=base['hit3_rate'] else ''}{round(hyb['hit3_rate']-base['hit3_rate'],1)}pp |",
          f"| MRR | {base['mrr']} | {hyb['mrr']} | {round(hyb['mrr']-base['mrr'],3)} |",
          "", "| 维度 | 基线命中率 | 混合命中率 |", "|---|---|---|"]
    for cat in ["短码", "多表", "应急", "常规"]:
        md.append(f"| {cat} | {base_dims[cat]['rate']}% | {hyb_dims[cat]['rate']}% |")
    md += ["", f"## Badcase 修复对照（基线 {len(base['miss'])} 条 → 混合 {len(hyb['miss'])} 条，修复 {len(fixed_ids)} 条）", "",
           "明细见 badcase_fix_log.jsonl；残余 miss（前 10）："]
    for m in hyb["miss"][:10]:
        md.append(f"- {m['test_id']} 「{m['query'][:28]}」 期望 {m['expected']}")
    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print("\n".join(md[:16]))


if __name__ == "__main__":
    asyncio.run(main())
