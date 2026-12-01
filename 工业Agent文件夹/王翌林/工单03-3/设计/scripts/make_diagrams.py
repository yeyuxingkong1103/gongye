#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""工单03-3 图表离线渲染：技术架构、单体/多 Agent 流程图、思维导图、三层记忆。

全部使用 Matplotlib Agg 后端生成 PNG，存放 设计/docs/images/，供设计说明与答辩使用。
"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "设计" / "docs" / "images"
IMAGES.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.sans-serif"] = ["SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def box(ax, x, y, w, h, text, color="#1f6feb", fontsize=8, textcolor="white"):
    ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                                boxstyle="round,pad=0.02,rounding_size=0.5",
                                linewidth=0, facecolor=color))
    ax.text(x, y, text, ha="center", va="center", fontsize=fontsize, color=textcolor)


def arrow(ax, x1, y1, x2, y2, color="#5b6b82", rad=0.0, label=""):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.1,
                                connectionstyle=f"arc3,rad={rad}"))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 1.5, label, fontsize=6.2,
                color="#475569", ha="center")


def canvas(title, size=(12, 7)):
    fig, ax = plt.subplots(figsize=size, dpi=150)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(2, 96, title, fontsize=13, color="#10365c", weight="bold")
    return fig, ax


def architecture():
    fig, ax = canvas("工业设备故障智能诊断 Agent · 四层技术架构")
    ax.text(2, 88, "接入层：HTTP JSON / FastAPI / Swagger", fontsize=10, color="#10365c", weight="bold")
    for i, name in enumerate(["/health", "/api/v1/diagnose", "/api/v1/sessions/{id}/resume",
                              "/api/v1/traces/{id}", "/api/v1/metrics", "/api/v1/safety/rules"]):
        box(ax, 10 + i * 15.6, 81, 14, 7.5, name, "#2f6f9f", 7)
    ax.text(2, 69, "Agent 编排层：LangGraph StateGraph + Checkpoint（thread_id=session_id）", fontsize=10,
            color="#10365c", weight="bold")
    for i, name in enumerate(["input_guard\n注入/权限", "intent\n黑话归一", "cache_lookup\n语义缓存",
                              "memory_recall\n三层记忆", "rag\n03-2 增强检索", "scada\n实时测点"]):
        box(ax, 9 + i * 15.4, 61, 14, 8.5, name, "#1f6feb", 6.8)
    for i, name in enumerate(["fuse\n证据融合", "reason\n约束生成", "safety_check\n红线校验",
                              "confidence\n置信度", "human_review\ninterrupt 审批", "output\n六字段JSON"]):
        box(ax, 9 + i * 15.4, 49, 14, 8.5, name, "#6d28d9", 6.8)
    ax.text(2, 37, "能力 / 工具层：可插拔、统一异常治理", fontsize=10, color="#10365c", weight="bold")
    tools = ["RAG 适配器\nDense+BM25+图谱", "SCADA-LTS\n超时/重试/降级", "证据融合\n一致性/冲突",
             "安全规则库\nLOTO 十条", "ERPMock\n备件库存", "EAMMock\n派工匹配"]
    for i, name in enumerate(tools):
        box(ax, 9 + i * 15.4, 29, 14, 8.5, name, "#0e7490", 6.8)
    ax.text(2, 17, "存储 / 模型层：未部署时同语义降级，storage_meta 显式披露", fontsize=10,
            color="#10365c", weight="bold")
    stores = ["State + Redis\n短期 TTL", "MongoDB\n情景记忆", "向量库+MySQL\n长期画像",
              "SQLite\nCheckpoint", "JSONL\nTrace", "MockLLM /\nvLLM"]
    for i, name in enumerate(stores):
        box(ax, 9 + i * 15.4, 9, 14, 8, name, "#3f4a5a", 6.8)
    for i in range(6):
        arrow(ax, 10 + i * 15.6, 77, 9 + i * 15.4, 65.5)
        arrow(ax, 9 + i * 15.4, 56.5, 9 + i * 15.4, 44.5)
        arrow(ax, 9 + i * 15.4, 44.5, 9 + i * 15.4, 33.5)
        arrow(ax, 9 + i * 15.4, 24.5, 9 + i * 15.4, 13)
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_architecture.png")
    plt.close(fig)


def flow_single():
    fig, ax = canvas("单体 Agent 工作流（含 LOTO 重生成、预算熔断与人工中断）", size=(12, 6.4))
    top = [("START", "#3f4a5a"), ("input_guard\n注入/权限", "#9a3412"), ("intent\n黑话归一", "#b45309"),
           ("cache_lookup\n语义缓存", "#0e7490"), ("memory_recall\n三层记忆", "#1f6feb"),
           ("rag\nTop-3+图谱", "#1f6feb"), ("scada\n并发取点", "#1f6feb"),
           ("fuse\n证据融合", "#6d28d9"), ("reason\n约束生成", "#6d28d9")]
    for i, (name, color) in enumerate(top):
        box(ax, 6 + i * 11, 76, 9.6, 11, name, color, 6.6)
        if i:
            arrow(ax, 6 + (i - 1) * 11 + 4.8, 76, 6 + i * 11 - 4.8, 76)
    # 下半段自右向左：reason → safety_check → safety_regen → confidence → 决策 → 人工 → 输出
    bottom = [("safety_check\n红线校验", "#b91c1c"), ("safety_regen\n补 LOTO", "#b45309"),
              ("confidence\n置信度", "#6d28d9"), ("review_decision\n是否转人工", "#0e7490"),
              ("human_review\ninterrupt", "#b91c1c"), ("output\n六字段 JSON", "#166534")]
    xs = [87.5, 72, 56.5, 41, 25.5, 10]
    for (name, color), x in zip(bottom, xs):
        box(ax, x, 48, 13, 11, name, color, 6.8)
    for left, right in zip(xs[1:], xs[:-1]):
        arrow(ax, right - 6.5, 48, left + 6.5, 48)
    arrow(ax, 94, 70.5, 90, 54)
    arrow(ax, 80.5, 42.5, 68.5, 42.5)
    ax.text(74.5, 55.5, "不合规重生成≤1次", fontsize=6.4, color="#b45309", ha="center")
    box(ax, 24, 27, 24, 8, "缓存命中：直接输出\nfinal_status=COMPLETED_CACHE_HIT", "#166534", 6.8)
    box(ax, 68, 27, 26, 8, "预算超限（>20 步 / >15 工具）\n强制转人工审核", "#b91c1c", 6.8)
    ax.text(50, 13, "所有节点经 traced_node 包装：步数/工具预算、重试退避、Span 埋点、增量合并 State",
            ha="center", fontsize=8.5, color="#334155")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_flow_single.png")
    plt.close(fig)


def flow_multi():
    fig, ax = canvas("多 Agent 协作：Supervisor 调度 + 结构化 Handoff（≤8 次）", size=(12, 6))
    box(ax, 50, 88, 22, 9, "Supervisor Agent\n任务委派/结果整合/冲突仲裁", "#10365c", 8)
    box(ax, 15, 66, 24, 11, "诊断 Agent\ndiagnosis_agent\nRAG+图谱+SCADA+推理", "#1f6feb", 7)
    box(ax, 50, 62, 24, 11, "备件 Agent\nspare_agent\nERP 库存/调拨（MOCK）", "#0e7490", 7)
    box(ax, 85, 66, 24, 11, "派工 Agent\ndispatch_agent\nEAM 匹配（MOCK）", "#6d28d9", 7)
    box(ax, 22, 38, 24, 9, "review_decision\n低置信/高风险→人工", "#b91c1c", 7)
    box(ax, 58, 38, 24, 9, "human_review\ninterrupt 持久化", "#b45309", 7)
    box(ax, 50, 18, 26, 9, "multi_output\n六字段 JSON + 仲裁依据", "#166534", 7)
    arrow(ax, 44, 84, 22, 72); arrow(ax, 38, 66, 38, 62); arrow(ax, 62, 62, 73, 66)
    ax.text(40, 64.5, "HO-1 上下文完整", fontsize=6.2, color="#475569")
    arrow(ax, 73, 62, 62, 62, rad=0.0, label="HO-2")
    arrow(ax, 85, 60, 60, 60, rad=0.0)
    ax.text(78, 61.5, "HO-3 → Supervisor", fontsize=6.2, color="#475569")
    arrow(ax, 50, 57, 34, 43); arrow(ax, 50, 57, 58, 43); arrow(ax, 34, 34, 44, 23)
    arrow(ax, 58, 34, 56, 23)
    ax.text(50, 8, "Handoff 携带 diagnosis / evidence_chain / safety / confidence / session_id；"
                   "超过 8 次自动转人工", ha="center", fontsize=8.5, color="#334155")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_flow_multi.png")
    plt.close(fig)


def mindmap():
    fig, ax = canvas("工单03-3 任务思维导图", size=(12, 7))
    box(ax, 50, 50, 22, 11, "工业故障诊断\nAgent 研发", "#10365c", 11)
    branches = [
        (17, 84, "任务1 Agent 架构\nState/Checkpoint/预算\nSupervisor+Handoff", "#1f6feb"),
        (83, 84, "任务2 SCADA 工具\n认证/并发/超时\n重试/降级/留痕", "#0e7490"),
        (84, 52, "任务3 证据融合\nTop-3+图谱+测点\n一致性与冲突", "#6d28d9"),
        (17, 52, "任务4 置信度\n四维加权+校准\n<0.75 转人工", "#b45309"),
        (22, 17, "任务5 安全与 JSON\n红线十条/注入防护\ninterrupt/受约束生成", "#b91c1c"),
        (52, 15, "任务6 性能优化\nLLMLingua/前缀/语义缓存\nTrace/版本矩阵", "#166534"),
        (82, 17, "任务7 三层记忆\nRedis/Mongo/向量库\nToken 成本治理", "#3f4a5a"),
        (50, 84, "进阶 垂域微调\nLoRA/QLoRA 对比\n（选做）", "#7c2d12"),
    ]
    for x, y, text, color in branches:
        box(ax, x, y, 23, 12, text, color, 7.2)
        arrow(ax, 50, 50, x, y + (6 if y < 50 else -6))
    ax.text(50, 32, "验收锚点：ERR04 综合案例、证据可溯源、注入成功率 0、低置信 100% 转人工",
            ha="center", fontsize=9, color="#475569")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_mindmap.png")
    plt.close(fig)


def memory():
    fig, ax = canvas("三层记忆与成本治理", size=(12, 6))
    box(ax, 18, 76, 24, 14, "短期记忆\nState + Redis TTL 1800s\n当前会话多轮上下文", "#1f6feb", 7.5)
    box(ax, 50, 76, 24, 14, "情景记忆\nMongoDB（JSONL 降级）\ndevice_id + session_id 排查过程", "#0e7490", 7.5)
    box(ax, 82, 76, 24, 14, "长期记忆\n向量库 + MySQL/SQLite\n跨会话设备画像/历史案例", "#6d28d9", 7.5)
    box(ax, 50, 48, 40, 11, "MemoryManager\n写入去重 / 过期归档 / 来源时间戳 / memory_id 追溯", "#10365c", 8)
    for x in (18, 50, 82):
        arrow(ax, x, 69, 50, 53.5)
    box(ax, 18, 26, 24, 11, "Prompt 压缩\nLLMLingua / 规则回退\n保留短码/单位/红线", "#b45309", 7.2)
    box(ax, 50, 26, 24, 11, "前缀缓存\n系统提示 + Few-shot\n版本键命中", "#b45309", 7.2)
    box(ax, 82, 26, 24, 11, "语义缓存\n相似 Query 复用\n阈值 + TTL", "#b45309", 7.2)
    arrow(ax, 50, 42, 18, 31.5); arrow(ax, 50, 42, 50, 31.5); arrow(ax, 50, 42, 82, 31.5)
    ax.text(50, 9, "成本报表：输入/输出 Token、模型调用次数、缓存命中节省量与单次诊断成本（元）",
            ha="center", fontsize=8.8, color="#334155")
    fig.tight_layout()
    fig.savefig(IMAGES / "diagram_memory.png")
    plt.close(fig)


def build_all() -> None:
    architecture()
    flow_single()
    flow_multi()
    mindmap()
    memory()


if __name__ == "__main__":
    build_all()
    print("diagrams generated ->", IMAGES)
