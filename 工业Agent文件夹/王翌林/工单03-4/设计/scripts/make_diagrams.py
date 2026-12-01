# -*- coding: utf-8 -*-
"""生成设计图：架构、状态机、存储分层、MCP 路由、业务闭环。

用法：python3 设计/scripts/make_diagrams.py
输出：设计/docs/images/*.png
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "设计" / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)

FONT = Path.home() / ".fonts" / "simhei.ttf"
if FONT.exists():
    font_manager.fontManager.addfont(str(FONT))
    plt.rcParams["font.family"] = "SimHei"
plt.rcParams["axes.unicode_minus"] = False

BLUE, GREEN, ORANGE, PURPLE, GREY = "#2f6fed", "#1f9d55", "#e08a1e", "#7a4fd0", "#6b7280"


def box(ax, x, y, w, h, text, color=BLUE, size=10):
    patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                           linewidth=1.4, edgecolor=color, facecolor=color + "18")
    ax.add_patch(patch)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size,
            color="#111827", wrap=True)


def arrow(ax, x1, y1, x2, y2, color=GREY):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=14,
                                 linewidth=1.3, color=color))


def canvas(title):
    fig, ax = plt.subplots(figsize=(14, 7.5))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 7.5)
    ax.axis("off")
    ax.set_title(title, fontsize=17, fontweight="bold", pad=12)
    return fig, ax


def figure_architecture():
    fig, ax = canvas("工单03-4 总体架构：智能工单 · ERP/EAM 集成 · 业务闭环")
    steps = [
        ("03-3 诊断 Agent\n六字段诊断 JSON", 0.4, BLUE),
        ("任务1 工单生成\nSchema/映射/幂等/状态机", 2.55, BLUE),
        ("任务2 ERP 备件\n并发/超时/重试/Fallback", 4.7, GREEN),
        ("任务3 EAM 派工\n资质过滤+0.4S+0.3E+0.2W+0.1L", 6.85, ORANGE),
        ("任务4 维修反馈\n专家审核/偏差标记", 9.0, PURPLE),
        ("任务5 知识沉淀\n快照/版本/回归/回滚", 11.15, PURPLE),
    ]
    for text, x, color in steps:
        box(ax, x, 4.6, 1.95, 1.1, text, color, 9)
    for index in range(len(steps) - 1):
        arrow(ax, steps[index][1] + 1.95, 5.15, steps[index + 1][1], 5.15)
    box(ax, 0.4, 2.9, 3.1, 1.0, "主管 HITL 审批\n审批人/时间/结论留痕", ORANGE)
    box(ax, 4.0, 2.9, 3.1, 1.0, "RBAC 基地/角色/资质隔离\n越权告警", ORANGE)
    box(ax, 7.6, 2.9, 3.0, 1.0, "SCADA 实时测点\nMOCK 显式标注", GREEN)
    box(ax, 11.1, 2.9, 2.4, 1.0, "MCP Server\n≥3 工具 + 动态发现", PURPLE)
    box(ax, 0.4, 1.15, 3.2, 1.1, "MySQL：工单主数据\n降级 SQLite", BLUE)
    box(ax, 4.0, 1.15, 3.1, 1.1, "Redis：队列/缓存/幂等\n降级进程内 TTL", GREEN)
    box(ax, 7.6, 1.15, 3.0, 1.1, "MongoDB：全文/日志\n降级 JSONL 集合", ORANGE)
    box(ax, 11.1, 1.15, 2.4, 1.1, "文件：JSON/JSONL\n快照/事件/Trace", GREY)
    ax.text(7.0, 0.45, "MOCK 策略：ERP/EAM/SCADA 均标注 data_status=MOCK，不冒充真实系统",
            ha="center", fontsize=10, color="#b91c1c")
    fig.savefig(OUT / "architecture.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def figure_state_machine():
    fig, ax = canvas("工单状态机（显式流转 + 双写 + 事件）")
    points = {"待创建": (1.2, 5.4), "待审批": (4.0, 5.4), "已派工": (6.8, 5.4),
              "维修中": (6.8, 2.9), "待审核": (9.6, 2.9), "已关闭": (12.2, 2.9),
              "已退回": (4.0, 1.0), "已取消": (9.6, 1.0)}
    colors = {"待创建": BLUE, "待审批": BLUE, "已派工": GREEN, "维修中": GREEN,
              "待审核": ORANGE, "已关闭": PURPLE, "已退回": "#b91c1c", "已取消": GREY}
    for name, (x, y) in points.items():
        box(ax, x, y, 1.7, 0.72, name, colors[name], 12)
    transitions = [("待创建", "待审批", "submit"), ("待审批", "已派工", "approve"),
                   ("已派工", "维修中", "start"), ("维修中", "待审核", "submit_feedback"),
                   ("待审核", "已关闭", "close"), ("待审批", "已退回", "reject"),
                   ("待审核", "已退回", "reject"), ("已退回", "待审批", "submit"),
                   ("已退回", "维修中", "rework")]
    for src, dst, label in transitions:
        x1, y1 = points[src]
        x2, y2 = points[dst]
        arrow(ax, x1 + 0.85, y1 + 0.36, x2 + 0.85, y2 + 0.36, GREY)
        ax.text((x1 + x2) / 2 + 0.85, (y1 + y2) / 2 + 0.44, label, fontsize=8,
                color="#374151")
    for name in ("待创建", "待审批", "已派工", "维修中", "待审核"):
        x, y = points[name]
        ax.text(x + 0.85, y - 0.32, "cancel → 已取消", fontsize=7, color=GREY, ha="center")
    ax.text(7.0, 0.35, "每次流转写 MySQL status_log + MongoDB workorder_docs + 领域事件",
            ha="center", fontsize=10, color="#111827")
    fig.savefig(OUT / "state_machine.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def figure_storage():
    fig, ax = canvas("分层存储与幂等设计")
    box(ax, 0.5, 4.8, 4.0, 1.4, "MySQL / SQLite\nworkorder_main（主数据）\nstatus_log / approval / event_outbox\n"
        "workorder_no + idempotency_key 双唯一", BLUE, 10)
    box(ax, 5.0, 4.8, 4.0, 1.4, "Redis / 进程内 TTL\n派工队列 dispatch_queue\n"
        "审批队列 / 库存缓存 TTL 300s\n审批令牌 TTL 1800s", GREEN, 10)
    box(ax, 9.5, 4.8, 4.0, 1.4, "MongoDB / JSONL\nworkorder_docs 全量快照\n"
        "erp_inventory_logs / tool_calls\nknowledge_cases / events", ORANGE, 10)
    box(ax, 0.5, 2.2, 6.2, 1.5,
        "幂等链路：诊断稳定哈希 → idempotency_key（唯一索引）\n"
        "重复建单返回既有工单 idempotent_replay=true，不产生重复派工", PURPLE, 10)
    box(ax, 7.2, 2.2, 6.3, 1.5,
        "审计链路：变更前值/变更后值 + 操作人 + 角色 + 时间\n"
        "状态流转、审批结论、库存回填、知识版本全部可追溯", ORANGE, 10)
    ax.text(7.0, 1.1, "外部服务未部署时自动降级，并在 storage_meta 与接口响应标注 FALLBACK",
            ha="center", fontsize=11, color="#b91c1c")
    fig.savefig(OUT / "storage_layers.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def figure_mcp():
    fig, ax = canvas("MCP 统一工具层：动态发现 + 写操作审批")
    box(ax, 0.4, 4.9, 2.5, 1.1, "诊断/派工 Agent", BLUE)
    box(ax, 3.6, 4.9, 2.9, 1.1, "tools/list 动态发现\nname + description", PURPLE)
    box(ax, 7.2, 4.9, 3.0, 1.1, "MCP Registry\n入参校验/超时/重试/错误码", GREEN)
    box(ax, 11.0, 4.9, 2.5, 1.1, "审批令牌\nHITL", ORANGE)
    arrow(ax, 2.9, 5.45, 3.6, 5.45)
    arrow(ax, 6.5, 5.45, 7.2, 5.45)
    arrow(ax, 10.2, 5.45, 11.0, 5.45)
    tools = [("scada.query_points\n只读", GREEN), ("erp.query_spare_inventory\n只读", GREEN),
             ("erp.commit_transfer\n写·需审批", ORANGE),
             ("eam.create_and_dispatch\n写·需审批", ORANGE),
             ("eam.update_workorder_status\n写·需审批", ORANGE),
             ("knowledge.publish_case\n写·需审批", ORANGE)]
    for index, (text, color) in enumerate(tools):
        box(ax, 0.4 + index * 2.25, 2.6, 2.05, 1.0, text, color, 9)
    for index in range(len(tools)):
        arrow(ax, 7.2 + 0.4, 4.9, 1.4 + index * 2.25, 3.6, GREY)
    ax.text(7.0, 1.3, "契约集中维护 contracts/tools/*.json；描述与返回值做注入清洗；"
                      "写工具 requiresApproval=true", ha="center", fontsize=11)
    fig.savefig(OUT / "mcp_routing.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def figure_closed_loop():
    fig, ax = canvas("业务闭环主链路（成功 / 缺件阻断）")
    steps = [("诊断 JSON", BLUE), ("创建工单", BLUE), ("ERP 库存校验", GREEN),
             ("派工推荐\n资质硬过滤", ORANGE), ("主管审批\nHITL", ORANGE),
             ("EAM 建单派工", ORANGE), ("维修开工", GREEN), ("反馈提交", PURPLE),
             ("专家审核", PURPLE), ("知识沉淀\n回归+回滚", PURPLE)]
    for index, (text, color) in enumerate(steps):
        x = 0.35 + index * 1.36
        box(ax, x, 4.6, 1.22, 1.05, text, color, 8)
        if index:
            arrow(ax, x - 0.14, 5.1, x, 5.1)
    box(ax, 0.35, 1.5, 5.6, 1.5,
        "阻断分支：ERP 超时/缺件\n→ stock_data_status=UNKNOWN 或 is_shortage=true\n"
        "→ 生成调拨草稿 DRAFT，禁止自动派工", "#b91c1c", 10)
    box(ax, 7.2, 1.5, 6.4, 1.5,
        "闭环产出：知识版本 v0.1.1 + Commit SHA\n"
        "Golden 样本 +1，回归 hit@3 ≥ 0.8，失败自动回滚并进异常队列", PURPLE, 10)
    arrow(ax, 9.0, 4.55, 3.1, 3.05, "#b91c1c")
    arrow(ax, 10.6, 4.55, 10.6, 3.05, PURPLE)
    fig.savefig(OUT / "closed_loop.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    figure_architecture()
    figure_state_machine()
    figure_storage()
    figure_mcp()
    figure_closed_loop()
    print("diagrams saved to", OUT)
