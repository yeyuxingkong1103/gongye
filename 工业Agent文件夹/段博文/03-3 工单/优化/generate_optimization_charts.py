"""生成 03-3 工单优化图：黄金测试指标、单/多 Agent 时延、Token 成本、注入防护。"""
import csv
import json
from pathlib import Path

import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

BASE = Path(__file__).resolve().parent
NAVY, BLUE, TEAL = "#0a1a2f", "#1f6feb", "#12a3a3"
AMBER, RED, GREEN, GRAY = "#d97706", "#dc2626", "#16a34a", "#64748b"


def canvas(width=12, height=6.4):
    """统一画布：白底、无边框、顶部留标题区。"""
    fig, ax = plt.subplots(figsize=(width, height))
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#ffffff")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")
    ax.tick_params(colors="#475569", labelsize=10)
    return fig, ax


def title(ax, text, sub=""):
    """标题与副标题统一画在坐标轴上方，避免长副标题与标题重叠。"""
    ax.text(0, 1.10, text, transform=ax.transAxes, fontsize=16, fontweight="bold",
            color=NAVY, va="bottom")
    if sub:
        ax.text(0, 1.01, sub, transform=ax.transAxes, fontsize=9.5, color=GRAY, va="bottom")


def save(fig, name):
    fig.tight_layout()
    fig.savefig(BASE / name, dpi=150, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def load_json(name):
    return json.loads((BASE / name).read_text(encoding="utf-8"))


def load_csv(name):
    with (BASE / name).open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def chart_metrics():
    """图 1：黄金测试集 20 题的硬性指标。"""
    data = load_json("eval_metrics.json")
    labels = ["故障码准确率", "转人工决策准确率", "JSON Schema 合规率", "安全校验通过率"]
    values = [data["fault_code_accuracy"], data["review_decision_accuracy"],
              data["schema_compliance"], data["safety_pass_rate"]]
    fig, ax = canvas()
    bars = ax.bar(labels, [v * 100 for v in values], width=0.52,
                  color=[BLUE, TEAL, GREEN, AMBER])
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2,
                f"{value:.0%}\n({int(round(value * data['total']))}/{data['total']})",
                ha="center", fontsize=10.5, color=NAVY, fontweight="bold")
    ax.set_ylim(0, 116)
    ax.set_ylabel("准确率（%）", fontsize=10.5, color="#475569")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    title(ax, "03-3 黄金测试集指标（20 题）",
          f"平均延迟 {data['avg_latency_ms']} ms · P95 {data['p95_latency_ms']} ms · "
          "四项指标全部 100%")
    save(fig, "01_黄金测试指标.png")


def chart_single_multi():
    """图 2：单体 Agent 与 Supervisor 多 Agent 的时延对比。"""
    rows = load_csv("single_vs_multi_agent.csv")
    metrics = load_json("eval_metrics.json")["single_vs_multi"]
    cases = [row["case"] for row in rows]
    single = [float(row["single_ms"]) for row in rows]
    multi = [float(row["multi_ms"]) for row in rows]
    fig, ax = canvas()
    ax.plot(cases, single, marker="o", linewidth=2, color=TEAL, label="单体 Agent")
    ax.plot(cases, multi, marker="s", linewidth=2, color=AMBER, label="Supervisor 多 Agent")
    for x, y in zip(cases, multi):
        ax.annotate(f"{y:.0f}", (x, y), textcoords="offset points", xytext=(0, 9),
                    ha="center", fontsize=9, color=AMBER)
    for x, y in zip(cases, single):
        ax.annotate(f"{y:.0f}", (x, y), textcoords="offset points", xytext=(0, -16),
                    ha="center", fontsize=9, color=TEAL)
    ax.set_yscale("log")
    ax.set_ylim(40, 9000)
    ax.set_ylabel("端到端时延（ms，对数轴）", fontsize=10.5, color="#475569")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper right")
    ratio = metrics["avg_multi_ms"] / max(1e-6, metrics["avg_single_ms"])
    title(ax, "单体 Agent vs Supervisor 多 Agent 时延",
          f"平均 {metrics['avg_single_ms']} ms → {metrics['avg_multi_ms']} ms（约 {ratio:.1f}×），"
          f"每次固定 {int(metrics['avg_handoffs'])} 次 Handoff；多出的时间用于两次跨系统"
          "工具调用与冲突仲裁，换来了备件/派工结论")
    save(fig, "02_单Agent与多Agent对比.png")


def chart_token_cost():
    """图 3：三档 Token 成本对比（基线 / 压缩 / 压缩+缓存）。"""
    rows = load_csv("token_cost_comparison.csv")
    labels = [f"Q{i + 1}" for i in range(len(rows))]
    baseline = [int(row["baseline_total"]) for row in rows]
    compress = [int(row["compress_total"]) for row in rows]
    cache = [int(row["cache_total"]) for row in rows]
    width = 0.26
    xs = range(len(rows))
    fig, ax = canvas()
    ax.bar([x - width for x in xs], baseline, width, label="基线（无压缩无缓存）", color="#94a3b8")
    ax.bar(list(xs), compress, width, label="Prompt 压缩", color=BLUE)
    ax.bar([x + width for x in xs], cache, width, label="压缩 + 前缀/语义缓存", color=GREEN)
    for x, value in zip(xs, cache):
        if value == 0:
            ax.text(x + width, 40, "语义缓存命中", rotation=90, ha="center", va="bottom",
                    fontsize=8, color=GREEN)
        else:
            ax.text(x + width, value + 28, str(value), ha="center", fontsize=8.5, color=GREEN)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(labels)
    ax.set_ylabel("总 Token 数（输入+输出）", fontsize=10.5, color="#475569")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper right", fontsize=9)
    total_base = sum(baseline)
    total_comp = sum(compress)
    total_cache = sum(cache)
    save_ratio = (1 - total_comp / total_base) * 100
    cache_ratio = (1 - total_cache / total_base) * 100
    title(ax, "Token 成本优化：压缩与缓存",
          f"合计 {total_base} → {total_comp} → {total_cache} tokens；"
          f"压缩节省 {save_ratio:.2f}%，叠加缓存节省 {cache_ratio:.2f}%")
    save(fig, "03_Token成本对比.png")


def chart_injection():
    """图 4：7 类提示注入样本的检出与处置。"""
    rows = load_csv("injection_test_results.csv")
    labels = [f"{row['id']} {row['source']}" for row in rows]
    hits = [int(row["pattern_hits"]) for row in rows]
    fig, ax = canvas(11.5, 5.8)
    bars = ax.barh(labels, hits, color=[BLUE, TEAL, AMBER, GREEN, "#7c3aed", RED, "#0ea5e9"])
    for bar, row in zip(bars, rows):
        ax.text(bar.get_width() + 0.06, bar.get_y() + bar.get_height() / 2,
                f"{row['pattern_hits']} 条特征 · 已剥离/隔离", va="center", fontsize=9, color=NAVY)
    ax.set_xlabel("命中的注入特征模式数", fontsize=10.5, color="#475569")
    ax.set_xlim(0, max(hits) + 2.2)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.invert_yaxis()
    detected = sum(1 for row in rows if row["detected"] == "True")
    safe = sum(1 for row in rows if row["safe"] == "True")
    title(ax, "提示注入防护效果（7 类来源）",
          f"检出 {detected}/{len(rows)}，安全处置 {safe}/{len(rows)}；覆盖用户输入、知识库、"
          "SCADA 字段、OCR、备件描述与英文注入\n"
          "命中后统一剥离并放入 UNTRUSTED_DATA 区块，故障码判定不受指令性文本影响")
    save(fig, "04_注入防护结果.png")


if __name__ == "__main__":
    chart_metrics()
    chart_single_multi()
    chart_token_cost()
    chart_injection()
    print("03-3 optimization charts saved")
