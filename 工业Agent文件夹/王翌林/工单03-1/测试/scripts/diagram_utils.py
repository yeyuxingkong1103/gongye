#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""用 Matplotlib 绘制技术架构图、数据流程图、思维导图与图谱 Schema。"""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "测试" / "docs" / "images"
IMAGES.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.sans-serif"] = ["SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def box(ax, x, y, w, h, text, color="#1f6feb", fontsize=10, textcolor="white"):
    from matplotlib.patches import FancyBboxPatch

    patch = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                           boxstyle="round,pad=0.02,rounding_size=0.6",
                           linewidth=0, facecolor=color)
    ax.add_patch(patch)
    ax.text(x, y, text, ha="center", va="center", fontsize=fontsize, color=textcolor)


def arrow(ax, x1, y1, x2, y2, color="#5b6b82"):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.2))


def diagram_architecture() -> None:
    fig, ax = plt.subplots(figsize=(10, 6), dpi=150)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(2, 94, "接入层（FastAPI）", fontsize=12, color="#10365c", weight="bold")
    for i, name in enumerate(["资产台账", "知识查询", "语义检索", "五元组", "运行指标"]):
        box(ax, 12 + i * 19, 84, 16, 7, name, "#2f6f9f")
    ax.text(2, 70, "服务层", fontsize=12, color="#10365c", weight="bold")
    for i, name in enumerate(["KnowledgeService", "AsyncParseRunner", "MultimodalPipeline",
                              "Extractor + Cleaner", "Chunker + Evaluator", "KnowledgeGraph"]):
        box(ax, 10 + i * 16, 60, 14.5, 7, name, "#1f6feb", 8.5)
    ax.text(2, 44, "存储层（可降级，storage_meta.json 标注真实后端）", fontsize=12,
            color="#10365c", weight="bold")
    stores = ["MySQL/SQLite\n资产台账", "MongoDB/文件库\nJSON+知识", "Redis/TTL\n热目录",
              "Qdrant/NumPy\n长期向量", "Neo4j/NetworkX\n故障图谱", "快照仓库\nNPZ+元数据"]
    for i, name in enumerate(stores):
        box(ax, 10 + i * 16, 30, 14.5, 9, name, "#2da44e", 8.5)
    for i in range(5):
        arrow(ax, 12 + i * 19, 80.5, 12 + i * 19, 64.5)
    for i in range(6):
        arrow(ax, 10 + i * 16, 56.5, 10 + i * 16, 35)
    ax.text(50, 12, "工单03-1 工业多模态知识工程 · 三层技术架构", ha="center",
            fontsize=13, color="#17233d")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_architecture.png")
    plt.close(fig)


def diagram_flow() -> None:
    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=150)
    ax.set_xlim(0, 110)
    ax.set_ylim(0, 60)
    ax.axis("off")
    row1 = ["21份文档\n8大类", "资产盘点\nID+SHA256", "结构解析\n页码/章节", "跨页表格合并\nLOTO绑定",
            "图纸识别\nQF/KM/FR/U1/PLC"]
    row2 = ["14字段抽取", "Pandas清洗\n前后对照", "Mongo索引\n复核队列", "三策略切块",
            "bge向量库\n快照可回滚", "五元组图谱\nCypher"]
    for i, name in enumerate(row1):
        x = 10 + i * 21
        box(ax, x, 46, 18, 8, name, "#2f6f9f", 8.5)
        if i:
            arrow(ax, x - 19.2, 46, x - 10.3, 46)
    arrow(ax, 94, 42, 94, 34)
    for i, name in enumerate(row2):
        x = 98 - i * 17
        box(ax, x, 27, 15, 8, name, "#1f6feb", 8.3)
        if i:
            arrow(ax, x + 16.2, 27, x + 8.2, 27)
    box(ax, 12, 9, 20, 6, "DWG 等无法解析\n→ parse_errors.jsonl", "#b35900", 8.5)
    arrow(ax, 10, 42, 12, 12)
    ax.text(55, 55.5, "文档 → 资产 → 多模态 → 知识 → 向量 → 图谱 → API", ha="center",
            fontsize=12, color="#17233d")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_flow.png")
    plt.close(fig)


def diagram_mindmap() -> None:
    fig, ax = plt.subplots(figsize=(10, 7), dpi=150)
    ax.set_xlim(-10, 10)
    ax.set_ylim(-7, 7)
    ax.axis("off")
    ax.text(0, 0, "工单03-1\n工业多模态知识工程", ha="center", va="center", fontsize=13,
            color="white", bbox=dict(boxstyle="round,pad=0.5", fc="#10365c", ec="none"))
    branches = {
        "设计": ["技术组件", "技术架构", "流程图/思维导图", "HTTP接口文档"],
        "研发": ["OOP 封装", "单文件≤300行", "详细注释", "可降级适配"],
        "测试": ["人工用例", "pytest 自动化", "压测 QPS/P95", "JMeter 方案"],
        "部署": ["conda 环境", "CUDA 检测", "安装/启动/停止"],
        "知识工程": ["资产盘点", "多模态识别", "14字段抽取", "三策略切块", "五元组图谱"],
    }
    for idx, (branch, leaves) in enumerate(branches.items()):
        angle = math.pi / 2 - idx * (2 * math.pi / 5)
        bx, by = 3.6 * math.cos(angle), 3.6 * math.sin(angle)
        ax.plot([0, bx], [0, by], color="#8a9bb5", lw=1.4)
        ax.text(bx, by, branch, ha="center", va="center", fontsize=11, color="white",
                bbox=dict(boxstyle="round,pad=0.3", fc="#1f6feb", ec="none"))
        for j, leaf in enumerate(leaves):
            spread = (j - (len(leaves) - 1) / 2) * 1.05
            lx = bx + 2.2 * math.cos(angle) - spread * math.sin(angle)
            ly = by + 2.2 * math.sin(angle) + spread * math.cos(angle)
            ax.plot([bx, lx], [by, ly], color="#c3cedd", lw=0.9)
            ax.text(lx, ly, leaf, ha="center", va="center", fontsize=7.5, color="#17233d",
                    bbox=dict(boxstyle="round,pad=0.25", fc="#eef3fa", ec="#c3cedd"))
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_mindmap.png")
    plt.close(fig)


def diagram_graph_schema() -> None:
    fig, ax = plt.subplots(figsize=(9, 5.8), dpi=150)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 60)
    ax.axis("off")
    nodes = {
        "设备": (12, 46, "#10365c"), "设备类型": (12, 24, "#2f6f9f"),
        "部件": (33, 36, "#1f6feb"), "故障码/现象": (55, 46, "#b35900"),
        "故障根因": (76, 46, "#8250df"), "维修方案": (76, 26, "#2da44e"),
        "备件": (94, 12, "#bf3989"), "安全规程": (55, 12, "#cf222e"),
        "点检标准": (33, 12, "#57606a"),
    }
    for name, (x, y, color) in nodes.items():
        box(ax, x, y, 16, 7, name, color, 10)
    edges = [
        ("设备", "部件", "包含"), ("设备类型", "部件", "包含"),
        ("部件", "故障码/现象", "出现"), ("故障码/现象", "故障根因", "对应"),
        ("故障根因", "维修方案", "维修措施"), ("维修方案", "备件", "需要"),
        ("故障码/现象", "安全规程", "必须遵守"), ("部件", "点检标准", "执行"),
        ("设备类型", "故障码/现象", "关联"),
    ]
    for src, dst, label in edges:
        x1, y1, _ = nodes[src]
        x2, y2, _ = nodes[dst]
        arrow(ax, x1, y1, x2, y2)
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 1.2, label, ha="center", fontsize=8, color="#4a5b73")
    ax.text(50, 57, "故障知识五元组 Schema（节点/关系均带 evidence）", ha="center",
            fontsize=12, color="#17233d")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_graph_schema.png")
    plt.close(fig)
