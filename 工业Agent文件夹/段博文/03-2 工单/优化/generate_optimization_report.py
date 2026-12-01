# -*- coding: utf-8 -*-
"""生成优化阶段的图表与 CSV：分题型对比、Token/延迟对比。

运行：python 优化/generate_optimization_report.py
"""
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

OUT = Path(__file__).resolve().parent
CODE = OUT.parent / "研发" / "代码"
DATA = CODE / "data" / "output"

FONT = "Microsoft YaHei"
for candidate in ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]:
    if Path(candidate).exists():
        fm.fontManager.addfont(candidate)
        FONT = fm.FontProperties(fname=candidate).get_name()
        break
plt.rcParams["font.family"] = FONT
plt.rcParams["axes.unicode_minus"] = False

BG, CARD, TEXT, MUTED = "#0d1829", "#16243a", "#e8eef8", "#8ea3bf"
CYAN, AMBER, BLUE = "#22d3ee", "#f59e0b", "#3b82f6"


def load(name):
    """读取评测产物。"""
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_csv(name, headers, rows):
    """写 CSV（带 BOM，Excel 可直接打开）。"""
    with open(OUT / name, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def hit3_chart(compare):
    """分题型 Hit@3 对比图。"""
    by_type = compare.get("by_type_compare", {})
    names = list(by_type.keys())
    base = [by_type[n]["baseline"] for n in names]
    enh = [by_type[n]["enhanced"] for n in names]
    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=170)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    x = range(len(names))
    ax.bar([i - 0.18 for i in x], base, width=0.36, color="#2e4a6b", label="基线")
    ax.bar([i + 0.18 for i in x], enh, width=0.36, color=CYAN, label="增强")
    for i, (b, e) in enumerate(zip(base, enh)):
        ax.text(i - 0.18, b + 1.5, f"{b:.0f}", color=MUTED, ha="center", fontsize=8)
        ax.text(i + 0.18, e + 1.5, f"{e:.0f}", color=TEXT, ha="center", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, color=TEXT, fontsize=9)
    ax.set_ylim(0, 112)
    ax.set_ylabel("Hit@3 %", color=MUTED)
    ax.tick_params(axis="y", colors=MUTED)
    ax.set_title("分题型 Hit@3：基线 vs 增强（Golden Set 123 题）", color=TEXT, fontsize=13, pad=14)
    ax.legend(facecolor=CARD, edgecolor="#22344f", labelcolor=TEXT)
    ax.grid(axis="y", color="#1c2c44", linewidth=0.6)
    for spine in ax.spines.values():
        spine.set_color("#22344f")
    fig.tight_layout()
    fig.savefig(OUT / "01_分题型Hit3对比.png", facecolor=BG)
    plt.close(fig)


def cost_chart(metrics):
    """Token 与延迟双面板图。"""
    token = metrics.get("token", {})
    latency = metrics.get("latency", {})
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.2), dpi=170)
    fig.patch.set_facecolor(BG)
    for ax in axes:
        ax.set_facecolor(BG)
        ax.tick_params(colors=MUTED)
        for spine in ax.spines.values():
            spine.set_color("#22344f")
    left, right = axes
    left.bar(["基线", "增强"], [token.get("baseline_avg", 0), token.get("enhanced_avg", 0)],
             color=["#2e4a6b", CYAN], width=0.5)
    for i, value in enumerate([token.get("baseline_avg", 0), token.get("enhanced_avg", 0)]):
        left.text(i, value + 20, f"{value:.0f}", color=TEXT, ha="center", fontsize=10)
    left.set_title(f"Token/题（下降 {token.get('reduction_pct', 0)}%）", color=TEXT, fontsize=12)
    left.set_ylabel("token", color=MUTED)
    left.grid(axis="y", color="#1c2c44", linewidth=0.6)

    base_lat = latency.get("baseline", {})
    enh_lat = latency.get("enhanced", {})
    labels = ["P50", "P95"]
    base_values = [base_lat.get("p50", 0), base_lat.get("p95", 0)]
    enh_values = [enh_lat.get("p50", 0), enh_lat.get("p95", 0)]
    x = range(2)
    right.bar([i - 0.18 for i in x], base_values, width=0.36, color="#2e4a6b", label="基线")
    right.bar([i + 0.18 for i in x], enh_values, width=0.36, color=AMBER, label="增强")
    for i, (b, e) in enumerate(zip(base_values, enh_values)):
        right.text(i - 0.18, b + 0.3, f"{b:.1f}", color=MUTED, ha="center", fontsize=8)
        right.text(i + 0.18, e + 0.3, f"{e:.1f}", color=TEXT, ha="center", fontsize=8)
    right.set_xticks(list(x))
    right.set_xticklabels(labels, color=TEXT)
    right.set_title("检索延迟（ms，目标 <800ms）", color=TEXT, fontsize=12)
    right.legend(facecolor=CARD, edgecolor="#22344f", labelcolor=TEXT)
    right.grid(axis="y", color="#1c2c44", linewidth=0.6)
    fig.tight_layout()
    fig.savefig(OUT / "02_Token与延迟对比.png", facecolor=BG)
    plt.close(fig)


def main():
    """生成全部 CSV 与图。"""
    compare = load("hit3_compare.json")
    metrics = load("metrics.json")
    by_type = compare.get("by_type_compare", {})
    save_csv("分题型Hit3对比.csv", ["题型", "基线Hit@3", "增强Hit@3", "提升pt"],
             [[name, values["baseline"], values["enhanced"],
               round(values["enhanced"] - values["baseline"], 2)] for name, values in by_type.items()])
    token = metrics.get("token", {})
    save_csv("Token对比.csv", ["项目", "基线", "增强", "变化"],
             [["Token/题", token.get("baseline_avg"), token.get("enhanced_avg"),
               f"-{token.get('reduction_pct')}%"],
              ["Token 总量", token.get("baseline_total"), token.get("enhanced_total"), "-"]])
    latency = metrics.get("latency", {})
    save_csv("延迟对比.csv", ["指标", "基线ms", "增强ms"],
             [["平均", latency.get("baseline", {}).get("avg"), latency.get("enhanced", {}).get("avg")],
              ["P50", latency.get("baseline", {}).get("p50"), latency.get("enhanced", {}).get("p50")],
              ["P95", latency.get("baseline", {}).get("p95"), latency.get("enhanced", {}).get("p95")]])
    hit3_chart(compare)
    cost_chart(metrics)
    print("优化图表与 CSV 已生成：", OUT)


if __name__ == "__main__":
    main()
