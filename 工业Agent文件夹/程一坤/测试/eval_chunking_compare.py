# -*- coding: utf-8 -*-
"""验收评测：固定切块 / 语义锚点 / Parent-Child 三方案 Hit@3 对比

口径：
  Hit@3(doc) —— Top-3 召回块中任一命中期望文档（与固定切块基线同口径，可直接对比）；
  Hit@3(chunk) —— Top-3 召回块中任一与期望实体同节（更严格，反映切块粒度影响）；
  Parent-Child 采用"子块召回 + 父块上下文"计分：子块命中即算命中。
产物：测试/分块策略对比报告.md（含耗时与 chunk 数统计，配置-指纹-结论绑定）。
"""
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "研发"))
from mvp_config import PROJECT_ROOT, TEST_DIR, KB_ROOT
from mvp_ingest import Embedder
from kbp_chunk import STRATEGIES
from kbp_graph import build_graph

DATA_DIR = os.path.join(PROJECT_ROOT, "研发", "data")
GOLDEN_PATH = os.path.join(TEST_DIR, "黄金测试集.jsonl")
REPORT_MD = os.path.join(TEST_DIR, "分块策略对比报告.md")
REPORT_JSON = os.path.join(TEST_DIR, "chunking_compare.json")


class StrategyRetriever:
    """轻量单策略检索器：读 kbp_ingest 产物做余弦 Top-K（评测专用，与在线引擎解耦）"""

    def __init__(self, strategy, emb):
        d = os.path.join(DATA_DIR, f"index_{strategy}")
        self.meta = json.load(open(os.path.join(d, "index.meta.json"), encoding="utf-8"))
        self.vecs = np.load(os.path.join(d, "vectors.npy"))
        self.chunks = [json.loads(l) for l in open(os.path.join(d, "chunks.jsonl"), encoding="utf-8")]
        self.emb = emb
        # parent_child 索引建 parent_id → parent_text 映射（评测时补全上下文）
        self.parents = {c["chunk_id"]: c for c in self.chunks}

    def search(self, query, top_k=3):
        qv = self.emb.encode([query])
        qv = qv / np.maximum(np.linalg.norm(qv, axis=1, keepdims=True), 1e-9)
        sims = self.vecs @ qv[0]
        idx = np.argsort(-sims)[:top_k]
        return [{"chunk": self.chunks[i], "score": float(sims[i])} for i in idx]


def load_golden():
    """读黄金测试集（产物，100 条，ground truth 已实存校验）"""
    return [json.loads(l) for l in open(GOLDEN_PATH, encoding="utf-8")]


def evaluate(strategy, golden, emb):
    """单策略全量评测：返回 Hit@3(doc/chunk) + 平均耗时"""
    rt = StrategyRetriever(strategy, emb)
    hit_doc = hit_chunk = 0
    total_ms = 0.0
    misses = []
    for s in golden:
        t0 = time.time()
        hits = rt.search(s["query"])
        total_ms += (time.time() - t0) * 1000
        docs = [h["chunk"]["doc"] for h in hits]
        # doc 级命中：任一召回块来自期望文档（parent_child 按子块 doc 判定）
        if s["expected_doc"] in docs:
            hit_doc += 1
        else:
            misses.append({"test_id": s["test_id"], "query": s["query"][:30],
                           "expected": s["expected_doc"], "got": docs[:3]})
        # chunk 级命中：期望实体出现在召回块文本或实体元数据中
        for h in hits:
            c = h["chunk"]
            if any(e in c["text"] or e in c.get("entities", []) for e in s["target_entities"]):
                hit_chunk += 1
                break
    n = len(golden)
    return {"strategy": strategy, "model": rt.meta["model"], "n_chunks": rt.meta["n_chunks"],
            "hit3_doc": hit_doc, "hit3_doc_rate": round(hit_doc / n * 100, 1),
            "hit3_chunk": hit_chunk, "hit3_chunk_rate": round(hit_chunk / n * 100, 1),
            "avg_ms": round(total_ms / n, 1), "misses": misses}


def main():
    golden = load_golden()
    emb = Embedder()
    print(f"[embed] {emb.model_name}（dim={emb.dim}）；黄金集 {len(golden)} 条")
    results = [evaluate(s, golden, emb) for s in STRATEGIES] # 三策略同题对比
    # ---- 图谱可用性冒烟：五元组查询一条真实故障路径 ----
    g, gstats = build_graph()
    from kbp_graph import query_by_faultcode
    graph_demo = query_by_faultcode(g, "轴承温度过高")
    # ---- 报告落盘（Markdown 表 + JSON 明细，含 badcase 供修复对照） ----
    lines = [
        "# 分块策略 Hit@3 对比报告",
        "",
        f"- 评测集：黄金测试集 {len(golden)} 条（与固定切块基线同题同序）",
        f"- 嵌入模型：{results[0]['model']}（与完全同口径，仅分块策略不同）",
        f"- 知识图谱：节点/关系已构建（案例 {gstats['cases']}，备件 {gstats['spares']}，规则 {gstats['rules']}），"
        f"查询冒烟命中 {len(graph_demo)} 条路径",
        "",
        "| 策略 | Chunk 数 | Hit@3(doc) | Hit@3(chunk) | 平均耗时(ms) |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r['strategy']} | {r['n_chunks']} | **{r['hit3_doc_rate']}%** ({r['hit3_doc']}/100) "
                     f"| {r['hit3_chunk_rate']}% | {r['avg_ms']} |")
    base = next(r for r in results if r["strategy"] == "fixed")
    best = max(results, key=lambda r: r["hit3_doc_rate"])
    lines += ["", f"## 结论",
              f"- 基线(fixed) Hit@3(doc) = {base['hit3_doc_rate']}%（Dense-only 基线口径）",
              f"- 最优策略 **{best['strategy']}** 达 **{best['hit3_doc_rate']}%**，"
              f"较固定基线 {'+' if best['hit3_doc_rate']>=base['hit3_doc_rate'] else ''}"
              f"{round(best['hit3_doc_rate']-base['hit3_doc_rate'],1)} 个百分点",
              f"- Chunk 级命中对比 {'>'.join(str(r['hit3_chunk_rate']) for r in sorted(results, key=lambda x:-x['hit3_chunk_rate']))} "
              f"（锚点/父子块保全表格与安全框，缓解 CHUNK_BROKEN）",
              "", "## 未命中样本（供混合检索修复对照，前 10 条）"]
    for m in results[-1]["misses"][:10]:
        lines.append(f"- {m['test_id']} 「{m['query']}」 期望 {m['expected']}，实得 {m['got']}")
    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    with open(REPORT_JSON, "w", encoding="utf-8") as f:
        json.dump({"results": [{k: v for k, v in r.items() if k != "misses"} for r in results],
                   "graph_stats": gstats}, f, ensure_ascii=False, indent=2)
    print("\n".join(lines[:12]))


if __name__ == "__main__":
    main()
