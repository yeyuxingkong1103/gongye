# -*- coding: utf-8 -*-
"""权重消融实验：验证 Authority / ItemAlign 两维特征的真实贡献。

运行：python 优化/ablation.py
产物：优化/消融实验.csv、优化/03_权重消融实验.png
"""
import asyncio
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "研发" / "代码"))

from retrieval_engine.data import KnowledgeBase          # noqa: E402
from retrieval_engine.eval.judge import judge            # noqa: E402
from retrieval_engine.pipeline import HybridRetriever    # noqa: E402
from retrieval_engine.rewrite import QueryRewriter       # noqa: E402
from retrieval_engine.utils import write_json           # noqa: E402

FONT = "Microsoft YaHei"
for candidate in ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]:
    if Path(candidate).exists():
        fm.fontManager.addfont(candidate)
        FONT = fm.FontProperties(fname=candidate).get_name()
        break
plt.rcParams["font.family"] = FONT
plt.rcParams["axes.unicode_minus"] = False

CONFIGS = [
    ("5 维（无来源/主键）", {"dense": 0.32, "bm25": 0.28, "exact": 0.22, "graph": 0.12,
                             "section": 0.06, "authority": 0.0, "item_align": 0.0}),
    ("6 维（+来源权威）", {"dense": 0.24, "bm25": 0.24, "exact": 0.17, "graph": 0.08,
                          "section": 0.05, "authority": 0.22, "item_align": 0.0}),
    ("7 维（+主键对齐，最终）", {"dense": 0.17, "bm25": 0.18, "exact": 0.15, "graph": 0.07,
                                "section": 0.03, "authority": 0.20, "item_align": 0.20}),
]


async def evaluate(retriever, rewriter, golden, weights):
    """在指定权重下跑完全部金标题。"""
    retriever.reranker.weights = dict(weights)
    hits3 = hits1 = 0
    for row in golden:
        rewrite = await rewriter.rewrite(row["question"])
        hits, _ = await retriever.retrieve(rewrite.normalized_query, rewrite.entities, 3)
        results = [{"chunk": hit.meta["chunk"], "rank": index} for index, hit in enumerate(hits, start=1)]
        hit, rank, _ = judge(row, results)
        hits3 += int(hit)
        hits1 += int(hit and rank == 1)
    total = len(golden)
    return round(hits3 / total * 100, 2), round(hits1 / total * 100, 2)


def main():
    """依次评测三组权重并画图。"""
    kb = KnowledgeBase()
    retriever = HybridRetriever(kb)
    rewriter = QueryRewriter()
    rows = []
    for name, weights in CONFIGS:
        hit3, top1 = asyncio.run(evaluate(retriever, rewriter, kb.golden, weights))
        rows.append({"配置": name, "Hit@3": hit3, "Top1": top1})
        print(name, "Hit@3", hit3, "Top1", top1)

    out = Path(__file__).resolve().parent
    import csv
    with open(out / "消融实验.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["配置", "Hit@3", "Top1"])
        writer.writeheader()
        writer.writerows(rows)

    fig, ax = plt.subplots(figsize=(10, 5.4), dpi=170)
    fig.patch.set_facecolor("#0d1829")
    ax.set_facecolor("#0d1829")
    names = [row["配置"] for row in rows]
    hit3 = [row["Hit@3"] for row in rows]
    top1 = [row["Top1"] for row in rows]
    x = range(len(names))
    ax.bar([i - 0.18 for i in x], hit3, width=0.36, color="#22d3ee", label="Hit@3")
    ax.bar([i + 0.18 for i in x], top1, width=0.36, color="#f59e0b", label="Top-1")
    for i, (a, b) in enumerate(zip(hit3, top1)):
        ax.text(i - 0.18, a + 1, f"{a}%", color="#e8eef8", ha="center", fontsize=9)
        ax.text(i + 0.18, b + 1, f"{b}%", color="#e8eef8", ha="center", fontsize=9)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, color="#e8eef8", fontsize=9)
    ax.set_ylim(0, 110)
    ax.set_ylabel("命中率 %", color="#8ea3bf")
    ax.tick_params(axis="y", colors="#8ea3bf")
    ax.set_title("七维精排权重消融实验（Golden Set 123 题）", color="#e8eef8", fontsize=13, pad=14)
    ax.legend(facecolor="#16243a", edgecolor="#22344f", labelcolor="#e8eef8")
    for spine in ax.spines.values():
        spine.set_color("#22344f")
    ax.grid(axis="y", color="#1c2c44", linewidth=0.6)
    fig.tight_layout()
    fig.savefig(out / "03_权重消融实验.png", facecolor="#0d1829")
    plt.close(fig)
    write_json(out / "消融实验.json", rows)
    print("已输出消融实验 CSV / PNG / JSON")


if __name__ == "__main__":
    main()
