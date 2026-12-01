#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""技术架构图、检索流程图、任务思维导图与图谱 Schema（Matplotlib 离线渲染）。"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "测试" / "docs" / "images"
IMAGES.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.sans-serif"] = ["SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def box(ax, x, y, w, h, text, color="#1f6feb", fontsize=9, textcolor="white"):
    patch = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                           boxstyle="round,pad=0.02,rounding_size=0.5",
                           linewidth=0, facecolor=color)
    ax.add_patch(patch)
    ax.text(x, y, text, ha="center", va="center", fontsize=fontsize, color=textcolor)


def arrow(ax, x1, y1, x2, y2, color="#5b6b82"):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.1))


def _canvas(title: str, size=(11, 6.4)):
    fig, ax = plt.subplots(figsize=size, dpi=150)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(2, 95, title, fontsize=13, color="#10365c", weight="bold")
    return fig, ax


def diagram_architecture() -> None:
    fig, ax = _canvas("工业混合检索与图谱增强引擎 · 三层架构")
    ax.text(2, 86, "接入层（FastAPI / JSON）", fontsize=10.5, color="#10365c", weight="bold")
    for i, name in enumerate(["/health 健康检查", "/api/v1/rewrite\n黑话改写", "/api/v1/search\n混合检索",
                              "/api/v1/diagnose\n诊断建议", "/api/v1/graph\n五元组", "/api/v1/metrics\n运行指标"]):
        box(ax, 10 + i * 15.5, 78, 14, 8, name, "#2f6f9f", 7.5)
    ax.text(2, 64, "服务层（RAGService 编排）", fontsize=10.5, color="#10365c", weight="bold")
    service = [("InjectionGuard\n注入剥离", "#9a3412"), ("QueryRewriter\n黑话标准化", "#b45309"),
               ("HybridRetriever\nDense+BM25 并发", "#1f6feb"), ("RRF Fusion\nk=60", "#1f6feb"),
               ("Reranker\n3s/重试2/降级", "#0e7490"), ("GraphEnhancer\n五元组推理", "#6d28d9")]
    for i, (name, color) in enumerate(service):
        box(ax, 9 + i * 15.4, 53, 14, 9, name, color, 7.2)
    ax.text(2, 38, "存储 / 模型层（未部署时同语义降级，storage_meta 标注）", fontsize=10.5,
            color="#10365c", weight="bold")
    stores = ["Redis 缓存\nTTL + 版本键", "MongoDB 检索明细\nTrace / Badcase", "Neo4j 图谱\nNetworkX 快照",
              "Qdrant/Milvus\nNumPy 向量", "bge-large-zh\n1024 维", "bge-reranker-v2-m3\ncross-encoder"]
    for i, name in enumerate(stores):
        box(ax, 9 + i * 15.4, 26, 14, 9, name, "#3f4a5a", 7.2)
    for i in range(6):
        arrow(ax, 10 + i * 15.5, 74, 9 + i * 15.4, 57.5)
        arrow(ax, 9 + i * 15.4, 48.5, 9 + i * 15.4, 30.5)
    ax.text(50, 8, "流程：Query → 注入剥离 → 黑话改写 → 双路召回 → RRF → 精排 → 图谱融合 → Top-3 + 证据链",
            ha="center", fontsize=9.5, color="#334155")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_architecture.png")
    plt.close(fig)


def diagram_flow() -> None:
    fig, ax = _canvas("检索流程与降级路径", size=(11, 5.6))
    steps = [("原始 Query", "#3f4a5a"), ("注入过滤\n剥离+留痕", "#9a3412"),
             ("黑话改写\n实体抽取", "#b45309"), ("Dense Top-20", "#1f6feb"),
             ("BM25 Top-30\n短码加权", "#1f6feb"), ("RRF 融合\n去重 k=60", "#0e7490"),
             ("Reranker 精排\n3s/重试2", "#0e7490"), ("图谱增强\n五元组", "#6d28d9"),
             ("Top-3\n+ 证据链", "#166534")]
    for i, (name, color) in enumerate(steps):
        box(ax, 6 + i * 10.8, 62, 9.4, 12, name, color, 7.0)
        if i:
            arrow(ax, 6 + (i - 1) * 10.8 + 4.7, 62, 6 + i * 10.8 - 4.7, 62)
    box(ax, 28, 34, 24, 9, "缓存命中：Redis 版本键\n直接返回并统计节省 Token", "#166534", 7.5)
    box(ax, 66, 34, 26, 9, "精排超时/异常：降级 RRF 顺序\nreranker_status=fallback", "#b91c1c", 7.5)
    arrow(ax, 33, 55, 31, 39)
    arrow(ax, 74, 55, 75, 39)
    ax.text(50, 12, "Dense 与 BM25 并行（asyncio.gather），p50/p95 与 Embedding Token 全程记账",
            ha="center", fontsize=9.5, color="#334155")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_flow.png")
    plt.close(fig)


def diagram_mindmap() -> None:
    fig, ax = _canvas("工单03-2 五大任务", size=(11, 6.2))
    box(ax, 50, 52, 20, 10, "工业增强\nRAG 引擎", "#10365c", 11)
    branches = [
        (15, 82, "1 黑话改写\n字典/实体/注入\n异步+Redis"),
        (82, 82, "2 双路召回\nDense Top20\nBM25 Top30"),
        (15, 22, "3 RRF+精排\n去重/超时降级\nTop-3"),
        (82, 22, "4 图谱增强\n故障五元组\n证据路径"),
        (50, 10, "5 服务与优化\n统一API/Trace\nBadcase/成本"),
    ]
    for x, y, text in branches:
        color = "#1f6feb" if "召回" in text or "RRF" in text else "#6d28d9"
        box(ax, x, y, 24, 12, text, color, 7.8)
        arrow(ax, 50, 52, x, y + (6 if y < 52 else -6))
    ax.text(50, 33, "统一评测：Hit@3 / Recall@3 / MRR / Token 成本 / p50 / p95", ha="center",
            fontsize=8.8, color="#475569")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_mindmap.png")
    plt.close(fig)


def diagram_graph_schema() -> None:
    fig, ax = _canvas("故障知识图谱 Schema（五元组 + 安全）", size=(11, 6))
    nodes = {"D1": (12, 72, "设备\nDevice", "#2f6f9f"), "C1": (34, 72, "部件\nComponent", "#2f6f9f"),
             "F1": (57, 72, "故障码\nFaultCode", "#b91c1c"), "CA1": (78, 55, "根因\nCause", "#b45309"),
             "M1": (57, 34, "维修措施\nMeasure", "#166534"), "S1": (30, 34, "备件\nSpare", "#0e7490"),
             "R1": (12, 20, "安全规程\nSafetyRule", "#6d28d9"), "I1": (78, 22, "点检标准\nInspection", "#4b5563")}
    for x, y, text, color in nodes.values():
        box(ax, x, y, 17, 10, text, color, 8)
    edges = [("D1", "C1", "CONTAINS"), ("C1", "F1", "OCCURS_ON"), ("F1", "CA1", "CAUSED_BY"),
             ("CA1", "M1", "FIXED_BY"), ("M1", "S1", "REQUIRES_PART"), ("F1", "R1", "GOVERNED_BY"),
             ("C1", "I1", "CHECKED_BY")]
    for src, dst, label in edges:
        x1, y1 = nodes[src][:2]
        x2, y2 = nodes[dst][:2]
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle="-|>", color="#64748b", lw=1.2,
                                    connectionstyle="arc3,rad=0.12"))
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 3, label, fontsize=6.5, color="#475569", ha="center")
    ax.text(50, 6, "所有节点/关系携带 evidence 与来源文档；Cypher MERGE 幂等导入 Neo4j",
            ha="center", fontsize=8.8, color="#334155")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_graph_schema.png")
    plt.close(fig)


def build_all() -> None:
    diagram_architecture()
    diagram_flow()
    diagram_mindmap()
    diagram_graph_schema()


if __name__ == "__main__":
    build_all()
    print("diagrams generated")
