"""生成 03-4 工单优化图：ERP 并发、MCP 工具路由、派工评分与资质过滤。"""
import csv
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

BASE = Path(__file__).resolve().parent
BACKEND = BASE.parent / "研发" / "代码" / "backend"
sys.path.insert(0, str(BACKEND))

NAVY, BLUE, TEAL = "#0a1a2f", "#1f6feb", "#12a3a3"
AMBER, RED, GREEN, GRAY = "#d97706", "#dc2626", "#16a34a", "#64748b"


def canvas(width=12, height=6.2):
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


def chart_erp():
    """图 1：ERP 串行 vs 并发查询时延。"""
    rows = load_csv("erp_latency_comparison.csv")
    summary = load_json("erp_latency_summary.json")
    rounds = [f"第{row['round']}轮" for row in rows]
    serial = [float(row["serial_ms"]) for row in rows]
    concurrent = [float(row["concurrent_ms"]) for row in rows]
    fig, ax = canvas()
    ax.plot(rounds, serial, marker="o", linewidth=2.2, color=RED, label="串行查询（5 个字段依次）")
    ax.plot(rounds, concurrent, marker="s", linewidth=2.2, color=GREEN, label="并发查询（asyncio.gather）")
    for x, y in zip(rounds, serial):
        ax.annotate(f"{y:.1f}", (x, y), textcoords="offset points", xytext=(0, 9),
                    ha="center", fontsize=9, color=RED)
    for x, y in zip(rounds, concurrent):
        ax.annotate(f"{y:.1f}", (x, y), textcoords="offset points", xytext=(0, -17),
                    ha="center", fontsize=9, color=GREEN)
    ax.set_ylabel("单次备件核验耗时（ms）", fontsize=10.5, color="#475569")
    ax.set_ylim(0, max(serial) * 1.28)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="center right")
    title(ax, "ERP 备件核验：串行 vs 并发",
          f"P95 {summary['serial_p95_ms']} ms → {summary['concurrent_p95_ms']} ms，"
          f"提升 {summary['p95_improvement_pct']:.2%}；{summary['note']}")
    save(fig, "01_ERP并发优化.png")


def chart_mcp():
    """图 2：MCP 动态路由 vs 硬编码路由准确率。"""
    summary = load_json("tool_selection_summary.json")
    rows = load_csv("tool_selection_results.csv")
    failed = [row for row in rows if row["hardcoded_ok"] == "False"]
    fig, ax = canvas(10.5, 5.6)
    bars = ax.bar(["硬编码关键词路由", "MCP 描述 + 语义打分"], 
                  [summary["hardcoded_accuracy"] * 100, summary["mcp_accuracy"] * 100],
                  width=0.42, color=["#94a3b8", BLUE])
    for bar, value in zip(bars, [summary["hardcoded_accuracy"], summary["mcp_accuracy"]]):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.2,
                f"{value:.1%}\n({int(round(value * summary['total']))}/{summary['total']})",
                ha="center", fontsize=11.5, fontweight="bold", color=NAVY)
    ax.set_ylim(0, 118)
    ax.set_ylabel("工具选择准确率（%）", fontsize=10.5, color="#475569")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    hint = failed[0]["query"] if failed else ""
    title(ax, "MCP 工具路由准确率对比",
          f"硬编码错判样本：{hint[:26]}… → 误选备件查询；MCP 依据工具描述正确识别为"
          f"建单派工\nStdio JSON-RPC 联通：{'通过' if summary.get('stdio_protocol_ok') else '未通过'}"
          f"；新增工具只需注册描述，不用改路由代码")
    save(fig, "02_MCP工具路由准确率.png")


def chart_dispatch():
    """图 3：派工评分构成与资质硬过滤（实时调用派工服务计算）。"""
    from app.services.dispatch import get_dispatch
    service = get_dispatch()
    certs = service.required_certifications("变频器", True)
    result = service.recommend("East_China", "变频器", certs, limit=3)
    weights = {"skill": 0.35, "experience": 0.25, "workload": 0.20, "location": 0.20}
    names = [item["name"] for item in result["candidates"]]
    skill = [item["breakdown"]["S_skill"] * weights["skill"] for item in result["candidates"]]
    experience = [item["breakdown"]["E_experience"] * weights["experience"] for item in result["candidates"]]
    workload = [item["breakdown"]["W_workload"] * weights["workload"] for item in result["candidates"]]
    location = [item["breakdown"]["L_location"] * weights["location"] for item in result["candidates"]]
    scores = [item["score"] for item in result["candidates"]]
    fig, ax = canvas(11, 6)
    ax.bar(names, skill, 0.5, label="技能资质 S ×0.35", color=BLUE)
    ax.bar(names, experience, 0.5, bottom=skill, label="维修经验 E ×0.25", color=TEAL)
    bottom2 = [a + b for a, b in zip(skill, experience)]
    ax.bar(names, workload, 0.5, bottom=bottom2, label="负荷适配 W ×0.20", color=AMBER)
    bottom3 = [a + b for a, b in zip(bottom2, workload)]
    ax.bar(names, location, 0.5, bottom=bottom3, label="位置适配 L ×0.20", color=GREEN)
    for x, total in zip(names, scores):
        ax.text(x, total + 0.02, f"{total:.3f}", ha="center", fontsize=11,
                fontweight="bold", color=NAVY)
    ax.set_ylim(0, max(scores) * 1.18)
    ax.set_ylabel("加权得分（0–1）", fontsize=10.5, color="#475569")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, ncol=2, loc="upper right", fontsize=9)
    excluded = result.get("excluded", [])
    title(ax, "派工推荐：评分构成与资质硬过滤",
          f"评分 = 0.35S + 0.25E + 0.20W + 0.20L；先按证书/在岗/基地做硬过滤，"
          f"共排除 {len(excluded)} 人\n"
          f"证书要求：{'、'.join(certs) or '无'}；Agent 只给推荐，写 EAM 前必须由主管审批")
    save(fig, "03_派工评分与资质过滤.png")


if __name__ == "__main__":
    chart_erp()
    chart_mcp()
    chart_dispatch()
    print("03-4 optimization charts saved")
