"""生成《接口性能对比图》：读取实测 CSV，绘制均值/P95 对比条形图。

运行：python "优化/plot_benchmark.py"
"""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt

matplotlib.use("Agg")
# 中文字体：Windows 自带 Microsoft YaHei，避免方块乱码
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

BASE = Path(__file__).resolve().parent
CSV_PATH = BASE / "接口探查实测数据.csv"
PNG_PATH = BASE / "接口性能对比图.png"


def load_rows():
    """读取 CSV，返回 (场景, 均值, P95) 三元组列表。"""
    rows = []
    with CSV_PATH.open(encoding="utf-8-sig") as fp:
        for r in csv.DictReader(fp):
            rows.append((r["接口场景"], float(r["均值ms"]), float(r["P95ms"])))
    return rows


def main() -> int:
    """绘制横向分组条形图并标注数值。"""
    rows = load_rows()
    labels = [r[0] for r in rows]
    avg = [r[1] for r in rows]
    p95 = [r[2] for r in rows]

    fig, ax = plt.subplots(figsize=(12, 6.4), dpi=150)
    y = range(len(labels))
    height = 0.36
    bars1 = ax.barh([i + height / 2 for i in y], avg, height, label="均值", color="#1f6feb")
    bars2 = ax.barh([i - height / 2 for i in y], p95, height, label="P95", color="#f0883e")

    # 数值标注，便于答辩时直接读数
    for bar in list(bars1) + list(bars2):
        width = bar.get_width()
        ax.text(width + 0.6, bar.get_y() + bar.get_height() / 2, f"{width:.1f}",
                va="center", fontsize=9, color="#333333")

    ax.set_yticks(list(y))
    ax.set_yticklabels(labels, fontsize=10)
    ax.invert_yaxis()  # 按 CSV 顺序自上而下
    ax.set_xlabel("耗时（毫秒，20 次迭代，预热 2 次）", fontsize=10)
    ax.set_title("工业诊断 Agent 接口探查性能对比（本地 Scada-LTS 契约等价服务）", fontsize=13, pad=12)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.legend(loc="lower right", frameon=False)

    # 关键优化点：批量取值相对串行取值的降幅
    serial, batch = avg[0], avg[1]
    ax.annotate(
        f"批量取值较单点串行降 {100 * (1 - batch / serial):.1f}%\n（{serial:.1f} ms → {batch:.1f} ms）",
        xy=(batch, 1), xytext=(max(avg) * 0.42, 2.55),
        fontsize=10, color="#0b6b3a",
        arrowprops=dict(arrowstyle="->", color="#0b6b3a", lw=1.2),
    )
    fig.tight_layout()
    fig.savefig(PNG_PATH)
    print("已生成：", PNG_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
