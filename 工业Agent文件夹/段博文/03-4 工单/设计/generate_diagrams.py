"""生成 03-4 设计图：业务闭环、工单状态机、技术架构、数据飞轮、ER 图、思维导图。"""
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle, Ellipse

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

OUT = Path(__file__).resolve().parent
NAVY, BLUE, TEAL = "#0a1a2f", "#1f6feb", "#12a3a3"
AMBER, RED, GREEN, GRAY = "#d97706", "#dc2626", "#16a34a", "#64748b"


def canvas(width=14, height=8):
    fig, ax = plt.subplots(figsize=(width, height))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    fig.patch.set_facecolor("#f6f9fd")
    return fig, ax


def box(ax, x, y, w, h, text, fc="#ffffff", ec=BLUE, fs=9.5, bold=False, color="#152238"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.25,rounding_size=0.8",
                                facecolor=fc, edgecolor=ec, linewidth=1.2))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
            fontweight="bold" if bold else "normal", color=color, linespacing=1.5)
    return (x, y, w, h)


def arrow(ax, start, end, text="", color=GRAY, rad=0.0, fs=8.5, style="-|>"):
    ax.add_patch(FancyArrowPatch(start, end, arrowstyle=style, mutation_scale=12,
                                 color=color, linewidth=1.3, connectionstyle=f"arc3,rad={rad}"))
    if text:
        ax.text((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 1.5, text,
                ha="center", fontsize=fs, color=color)


def title(ax, text, sub=""):
    ax.text(4, 95, text, fontsize=17, fontweight="bold", color=NAVY)
    if sub:
        ax.text(4, 91, sub, fontsize=9.5, color="#6b7a92")


def save(fig, name):
    fig.savefig(OUT / name, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def closed_loop():
    fig, ax = canvas(15, 7.6)
    title(ax, "03-4 工单业务闭环流程图", "诊断承接 → 建单 → 备件核验 → 资质派工 → EAM → 维修反馈 → 专家审核 → 知识飞轮")
    stages = [
        (3, 58, "03-3 诊断 JSON\n六要素 + 证据链", "#eef5ff"),
        (17, 58, "校验与拦截\n证据/安全/置信度", "#fff7f7"),
        (31, 58, "生成标准工单\n六要素 + 幂等", "#ffffff"),
        (45, 58, "ERP 备件核验\n并发 / 超时降级", "#ffffff"),
        (59, 58, "资质硬过滤 + 评分\n派工推荐", "#ffffff"),
        (73, 58, "主管审批\n生成 EAM 工单", "#fff4e5"),
    ]
    for x, y, text, fc in stages:
        box(ax, x, y, 12.5, 13, text, fc=fc, fs=8.8)
    for i in range(len(stages) - 1):
        arrow(ax, (stages[i][0] + 12.5, 64.5), (stages[i + 1][0], 64.5), color=BLUE)
    # 下行闭环
    bottom = [
        (73, 26, "维修执行\n反馈实际根因/步骤/备件/工时", "#ffffff"),
        (55, 26, "专家审核\n通过/退回/补充/驳回", "#fff4e5"),
        (37, 26, "知识飞轮\n去重 → 校验 → 快照", "#eef5ff"),
        (19, 26, "版本发布\n向量库/图谱/Golden", "#e7f8ee"),
        (3, 26, "回归测试\n不通过自动回滚", "#fff7f7"),
    ]
    for x, y, text, fc in bottom:
        box(ax, x, y, 15, 13, text, fc=fc, fs=8.8)
    arrow(ax, (79, 58), (79, 39), color=GRAY, text="维修")
    arrow(ax, (73, 32.5), (70, 32.5), color=GRAY)
    arrow(ax, (55, 32.5), (52, 32.5), color=GRAY)
    arrow(ax, (37, 32.5), (34, 32.5), color=GRAY)
    arrow(ax, (19, 32.5), (18, 32.5), color=GRAY)
    arrow(ax, (10.5, 39), (10.5, 56), color=AMBER, text="经验回灌", rad=0)
    box(ax, 3, 6, 88, 11, "工程红线：写操作（EAM 建单 / 扣减库存 / 正式调拨）必须主管审批；"
        "缺件只生成调拨草稿；知识必须专家审核通过才发布；跨基地访问实时告警",
        fc="#fff7f7", ec=RED, fs=9.5)
    save(fig, "01_业务闭环流程图.png")


def state_machine():
    fig, ax = canvas(13, 8)
    title(ax, "03-4 工单状态机", "只允许白名单流转，所有变更写入状态日志与事件总线")
    states = {
        "PENDING_CREATE": (6, 62, "待创建", "#f1f5f9"),
        "PENDING_APPROVAL": (34, 62, "待审批", "#fff4e5"),
        "DISPATCHED": (62, 62, "已派工", "#eef5ff"),
        "IN_PROGRESS": (62, 34, "维修中", "#eef5ff"),
        "PENDING_REVIEW": (34, 34, "待审核", "#fff4e5"),
        "CLOSED": (6, 34, "已关闭", "#e7f8ee"),
        "CANCELLED": (78, 8, "已取消", "#fff7f7"),
    }
    for key, (x, y, label, fc) in states.items():
        box(ax, x, y, 20, 11, label, fc=fc, bold=True, fs=11)
    arrow(ax, (26, 67.5), (34, 67.5), color=BLUE)
    arrow(ax, (54, 67.5), (62, 67.5), color=BLUE)
    arrow(ax, (72, 62), (72, 45), color=BLUE)
    arrow(ax, (62, 39.5), (54, 39.5), color=BLUE)
    arrow(ax, (34, 39.5), (26, 39.5), color=GREEN)
    arrow(ax, (54, 43), (62, 43), color=AMBER, rad=-0.25, fs=8)
    ax.text(53, 47, "退回重修", fontsize=8.5, color=AMBER, ha="center")
    arrow(ax, (80, 62), (90, 19), color=RED, rad=-0.15)
    ax.text(86, 40, "取消", fontsize=8.5, color=RED)
    ax.text(3, 3, "可取消：待创建 / 待审批 / 已派工 → 已取消；非法流转直接拒绝；每次流转记录 from/to/operator/reason/timestamp", fontsize=9, color=GRAY)
    save(fig, "02_工单状态机.png")


def tech_arch():
    fig, ax = canvas(14, 8.2)
    title(ax, "03-4 技术架构图", "接口层 / 业务服务层 / 集成层 / 存储层 / 治理层")
    layers = [
        (4, 76, 92, 11, "接入层：工单看板前端 · FastAPI · 03-3 诊断 JSON 承接 · 事件查询", "#eef5ff"),
        (4, 56, 92, 16, "业务服务层：工单生成（校验/幂等）· 状态机 · 备件核验 · 智能派工\n"
                        "维修反馈 · 专家审核 · 知识飞轮（去重/校验/快照/回归/回滚）· 权限与审计", "#ffffff"),
        (4, 38, 92, 14, "集成层：ERP 库存工具（异步并发/重试/降级）· EAM 工单工具（写操作审批）\n"
                        "MCP Server（tools/list · tools/call · requiresApproval）· 动态工具路由", "#ffffff"),
        (4, 20, 92, 14, "存储层：MySQL 工单主数据（开发态 SQLite）· Redis 队列/幂等锁/缓存\n"
                        "MongoDB 工单 JSON 与执行记录 · 知识向量库/图谱 JSON · Commit SHA 版本关联", "#ffffff"),
        (4, 4, 92, 12, "治理层：角色/基地权限 · 越权实时告警 · 写操作红线 · 数据真实性标记\n"
                       "统一事件总线 · 全链路 Trace · 回归阈值 90% 与自动回滚", "#fff7f7"),
    ]
    for x, y, w, h, text, fc in layers:
        box(ax, x, y, w, h, text, fc=fc, fs=9.4)
    for y in (76, 56, 38, 20):
        arrow(ax, (50, y), (50, y - 2), color=GRAY, style="<|-|>")
    save(fig, "03_技术架构图.png")


def flywheel():
    fig, ax = canvas(11, 9)
    title(ax, "03-4 维修知识数据飞轮", "每一次审核通过的维修都让下一轮诊断更准确")
    center = (50, 46)
    ax.add_patch(Circle(center, 12, facecolor="#0a1a2f", edgecolor=NAVY))
    ax.text(50, 46, "知识资产\n持续增值", color="white", ha="center", va="center", fontsize=12, fontweight="bold")
    steps = [
        ("工单沉淀", "审核通过", 50, 82, "#eef5ff"),
        ("案例抽取", "根因/步骤/备件", 80, 65, "#ffffff"),
        ("去重与校验", "相似度 0.85", 86, 36, "#ffffff"),
        ("快照与发布", "版本 + Commit", 68, 12, "#e7f8ee"),
        ("回归测试", "通过率 ≥ 90%", 32, 12, "#fff4e5"),
        ("向量/图谱更新", "03-3 立即可检索", 14, 36, "#ffffff"),
        ("异常队列", "重复/缺字段", 20, 65, "#fff7f7"),
    ]
    for label, detail, x, y, fc in steps:
        box(ax, x - 8, y - 4, 16, 8, f"{label}\n{detail}", fc=fc, fs=8.6)
    coords = [(50, 78), (76, 63), (82, 36), (66, 16), (34, 16), (18, 36), (24, 61)]
    for i, (start, end) in enumerate(zip(coords, coords[1:] + coords[:1])):
        arrow(ax, start, end, color=TEAL if i not in (2, 5) else AMBER, rad=-0.12)
    ax.text(3, 3, "发布失败或回归不通过：自动回滚到上一快照，并把失败原因写入异常队列，禁止静默丢弃", fontsize=8.8, color=GRAY)
    save(fig, "04_数据飞轮图.png")


def er_diagram():
    fig, ax = canvas(14, 8.4)
    title(ax, "03-4 数据模型 ER 图", "工单主表 + 状态日志 + 备件/派工子文档 + 知识案例 + 审核记录")
    box(ax, 3, 40, 25, 46,
        "workorders 工单主表\n─────────────\nPK workorder_id\nworkorder_no\nsource_diagnosis_id\ndevice_id / site\nfault_code / status\nassignee / eam_no\ncreated_at",
        fc="#eef5ff", fs=8.8)
    box(ax, 37, 78, 25, 12,
        "status_logs 状态日志\n─────────────\nPK id / FK workorder_id\nfrom_status / to_status\noperator / reason / ts",
        fc="#ffffff", fs=8.2)
    box(ax, 37, 60, 25, 12,
        "spares 备件明细\n─────────────\nFK workorder_id / part_no\nlocal_stock / status\nstock_data_status",
        fc="#ffffff", fs=8.2)
    box(ax, 37, 42, 25, 12,
        "workorder_docs 工单文档\n─────────────\nPK workorder_id\ndocument(JSON)\nevents[] / updated_at",
        fc="#ffffff", fs=8.2)
    box(ax, 37, 24, 25, 12,
        "dispatch 派工信息\n─────────────\nFK workorder_id\ntechnician_id / approved_by\nscore / certifications[]",
        fc="#ffffff", fs=8.2)
    box(ax, 70, 78, 27, 12,
        "feedback 维修反馈\n─────────────\nFK workorder_id\nactual_root_cause\nactual_steps / hours",
        fc="#ffffff", fs=8.2)
    box(ax, 70, 58, 27, 12,
        "knowledge_cases 知识案例\n─────────────\nPK case_id / FK workorder_id\nfault_code / root_cause\nversion / commit_sha",
        fc="#e7f8ee", fs=8.2)
    box(ax, 70, 38, 27, 12,
        "expert_reviews 审核\n─────────────\nFK workorder_id\ndecision / reviewer\nmismatch_with_agent",
        fc="#fff4e5", fs=8.2)

    # 工单主表 → 中列四个子表（水平/短斜线，不穿越任何框）
    arrow(ax, (28, 84), (37, 84), color=GRAY, style="-|>")
    arrow(ax, (28, 72), (37, 66), color=GRAY, style="-|>")
    arrow(ax, (28, 56), (37, 48), color=GRAY, style="-|>")
    arrow(ax, (28, 44), (37, 30), color=GRAY, style="-|>")

    # 工单主表 → 右列（走 y=76 的横向间隙 + x=66 的纵向间隙）
    ax.plot([28, 66], [76, 76], color=GRAY, linewidth=1.1, zorder=0)
    ax.plot([66, 66], [44, 84], color=GRAY, linewidth=1.1, zorder=0)
    arrow(ax, (66, 84), (70, 84), color=GRAY, style="-|>")
    arrow(ax, (66, 64), (70, 64), color=GRAY, style="-|>")
    arrow(ax, (66, 44), (70, 44), color=GRAY, style="-|>")

    # 维修反馈 → 知识案例（同一列，垂直连接）
    arrow(ax, (83, 78), (83, 70), color=GRAY, style="-|>")

    ax.text(3, 10, "说明：开发态用 SQLite/JSON 同构实现，字段与生产 MySQL/MongoDB 一致；"
                   "知识案例额外记录 Commit SHA 以支持版本关联与回滚", fontsize=9, color=GRAY)
    save(fig, "05_数据模型ER图.png")


def mindmap():
    fig, ax = canvas(13, 8.2)
    title(ax, "03-4 智能工单 Agent 设计思维导图", "")
    ax.add_patch(Ellipse((50, 47), 26, 11, facecolor=NAVY, edgecolor=NAVY))
    ax.text(50, 47, "智能工单 Agent", color="white", ha="center", va="center", fontsize=14, fontweight="bold")
    branches = [
        ("工单生成", "六要素映射\n校验拦截\n幂等建单\n状态机", 16, 78, "#eef5ff"),
        ("系统集成", "ERP 并发查询\n超时降级\nEAM 写操作\nMCP 工具", 80, 78, "#f1f0ff"),
        ("智能派工", "资质硬过滤\n0.35S+0.25E\n+0.20W+0.20L\n主管审批", 84, 30, "#fff4e5"),
        ("业务闭环", "维修反馈\n专家审核\n知识飞轮\n回归回滚", 18, 28, "#e7f8ee"),
        ("安全治理", "角色/基地权限\n越权告警\n写操作红线\n数据真实性", 50, 10, "#ffffff"),
    ]
    for label, detail, x, y, color in branches:
        box(ax, x - 9, y - 4, 18, 8, label, fc=color, ec=BLUE, bold=True, fs=10.5)
        ax.plot([50, x], [47, y if y > 47 else y + 4], color="#9db8dd", linewidth=1.1, zorder=0)
        ax.text(x, y - 8, detail, ha="center", va="top", fontsize=8.8, color="#51657f", linespacing=1.5)
    save(fig, "06_思维导图.png")


if __name__ == "__main__":
    closed_loop()
    state_machine()
    tech_arch()
    flywheel()
    er_diagram()
    mindmap()
    print("diagrams saved")
