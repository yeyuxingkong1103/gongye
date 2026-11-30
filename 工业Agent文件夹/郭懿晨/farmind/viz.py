"""可视化 / 测试截图生成。

用 matplotlib 生成测试结果图表与「控制台截图」，作为各工单 测试/截图
目录下的过程证据图片。统一处理中文字体，避免方块乱码。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence

import matplotlib
matplotlib.use("Agg")  # 无界面后端，便于在脚本/CI 中出图
import matplotlib.pyplot as plt

# 中文字体候选（Windows 常见）
for _font in ("Microsoft YaHei", "SimHei", "SimSun", "DejaVu Sans"):
    try:
        matplotlib.rcParams["font.sans-serif"] = [_font] + matplotlib.rcParams["font.sans-serif"]
        matplotlib.rcParams["axes.unicode_minus"] = False
        break
    except Exception:
        continue

COLORS = ["#2E86DE", "#10AC84", "#EE5A24", "#F79F1F", "#5f27cd", "#576574"]


def _ensure(path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def bar_chart(labels: Sequence[str], values: Sequence[float], title: str,
              path: Path, ylabel: str = "", color: str = "#2E86DE", fmt: str = "{:.2f}") -> Path:
    """柱状图（用于通过率、指标对比、QPS 等）。"""
    path = _ensure(path)
    fig, ax = plt.subplots(figsize=(9, 4.5), dpi=120)
    bars = ax.bar(range(len(labels)), values, color=color, width=0.6)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=20, ha="right", fontsize=9)
    ax.set_title(title, fontsize=13)
    ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=0.3)
    for b, v in zip(bars, values):
        ax.text(b.get_x() + b.get_width() / 2, v, fmt.format(v), ha="center", va="bottom", fontsize=9)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def multi_bar(groups: Sequence[str], series: Dict[str, Sequence[float]],
              title: str, path: Path, ylabel: str = "") -> Path:
    """分组柱状图（多方案对比，如基线 vs 锚点 vs Parent-Child）。"""
    path = _ensure(path)
    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=120)
    n = len(series)
    width = 0.8 / max(n, 1)
    import numpy as np
    x = np.arange(len(groups))
    for i, (name, vals) in enumerate(series.items()):
        ax.bar(x + i * width - 0.4 + width / 2, vals, width, label=name,
               color=COLORS[i % len(COLORS)])
    ax.set_xticks(x)
    ax.set_xticklabels(groups, rotation=15, ha="right", fontsize=9)
    ax.set_title(title, fontsize=13)
    ax.set_ylabel(ylabel)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def line_chart(x: Sequence[float], series: Dict[str, Sequence[float]],
               title: str, path: Path, xlabel: str = "", ylabel: str = "") -> Path:
    """折线图（并发-时延曲线等）。"""
    path = _ensure(path)
    fig, ax = plt.subplots(figsize=(9, 4.5), dpi=120)
    for i, (name, vals) in enumerate(series.items()):
        ax.plot(x, vals, marker="o", label=name, color=COLORS[i % len(COLORS)])
    ax.set_title(title, fontsize=13)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def text_panel(title: str, body: str, path: Path, max_chars: int = 1800) -> Path:
    """把文本渲染成「控制台截图」样式的图片，用作运行效果证据。"""
    path = _ensure(path)
    body = body[:max_chars]
    fig = plt.figure(figsize=(11, 7), dpi=110)
    fig.patch.set_facecolor("#1e1e1e")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    ax.text(0.02, 0.97, title, color="#4ec9b0", fontsize=13, va="top", family="monospace")
    ax.text(0.02, 0.90, body, color="#d4d4d4", fontsize=8.5, va="top",
            family="monospace", wrap=True)
    fig.savefig(path, facecolor=fig.get_facecolor())
    plt.close(fig)
    return path


def test_report_image(case_names: Sequence[str], statuses: Sequence[bool],
                      title: str, path: Path) -> Path:
    """单元测试结果图：绿色通过 / 红色失败。"""
    path = _ensure(path)
    fig, ax = plt.subplots(figsize=(10, 4.5), dpi=120)
    colors = ["#10AC84" if ok else "#EE5A24" for ok in statuses]
    ax.barh(range(len(case_names)), [1] * len(case_names), color=colors)
    ax.set_yticks(range(len(case_names)))
    ax.set_yticklabels([n[:38] for n in case_names], fontsize=8)
    ax.invert_yaxis()
    passed = sum(statuses)
    ax.set_title(f"{title}  ——  通过 {passed}/{len(statuses)}", fontsize=13)
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path
