# -*- coding: utf-8 -*-
"""
生成工单01 架构类示意图（第 2 组）
=================================
产出：
    04_LangGraph诊断Agent技术架构图.png
    05_数据资产与知识流水线图.png
    06_诊断闭环接口时序图.png

运行方式：python generate_diagrams_arch.py
"""
import os
from diagram_utils import COLORS, new_canvas, title, card, arrow, band, note, save

OUT = os.path.dirname(os.path.abspath(__file__))


def fig4_langgraph():
    """图4：LangGraph 诊断 Agent 五层技术架构（自下而上：输入→知识→工具→编排→输出）。"""
    fig, ax = new_canvas(16, 10.5)
    title(ax, "LangGraph 诊断 Agent 技术架构图",
          "多模态输入 → 黑话转写 → MinerU 解析与混合检索/图谱 → SCADA/ERP 工具调用 → 结构化 JSON 工单与数据飞轮")

    # 五个横向分区（从下往上）
    bands = [
        (3, 6, 94, 13, "① 多模态输入层", ["文本 / 语音", "现场照片", "设备铭牌", "SCADA 告警"], COLORS["blue"]),
        (3, 23, 94, 13, "② 术语规范化层", ["车间黑话识别", "故障码/元器件抽取", "同义词归一", "歧义澄清反问"], COLORS["orange"]),
        (3, 40, 94, 14, "③ 知识与检索层", ["MinerU 版面解析", "工业锚点分块", "Dense+BM25+RRF", "Neo4j 五元组图谱"], COLORS["cyan"]),
        (3, 58, 94, 13, "④ 工具调用层", ["Scada-LTS 实时点值", "活跃告警检索", "ERP 备件核验", "EAM 派工校验"], COLORS["green"]),
        (3, 75, 94, 14, "⑤ 编排与输出层", ["LangGraph 状态机", "安全 LOTO 拦截", "置信度分流", "6 要素 JSON 工单"], COLORS["purple"]),
    ]
    for x, y, w, h, name, items, color in bands:
        band(ax, x, y, w, h, name)
        for i, it in enumerate(items):
            card(ax, x + 2 + i * 23.0, y + 2.2, 20.6, 7.2, it, color, fontsize=9.2)

    # 层间向上的主流程箭头
    for y in (19, 36, 54, 71):
        arrow(ax, (14, y), (14, y + 3.6), color=COLORS["navy"], lw=1.8)
    # 左侧回环：输出层 → 知识与检索层（数据飞轮，沿左侧留白走廊向下）
    arrow(ax, (1.4, 79), (1.4, 47), color=COLORS["orange"], lw=1.5, ls="--")
    ax.text(1.4, 82.6, "数据飞轮", ha="left", va="center", fontsize=8.0,
            color=COLORS["orange"], zorder=3)

    # 安全红线说明
    note(ax, 50, 1.4, "强制规则：任何输出必须先通过《电气安全红线十条》LOTO 校验，缺失“断电→验电→放电→接地→挂牌”即判定不合格并重构。",
         fontsize=9.2, ha="center", color=COLORS["orange"])
    save(fig, os.path.join(OUT, "04_LangGraph诊断Agent技术架构图.png"))


def fig5_pipeline():
    """图5：数据资产盘点与知识流水线（8 目录 → 17 文档 → 向量库 + 图谱 → Agent）。"""
    fig, ax = new_canvas(16, 9)
    title(ax, "数据资产与知识流水线：从 8 大目录 17 份 Markdown 到可检索、可推理的知识底座",
          "左：源文件盘点；中：解析/分块/打标；右：双库存储与消费")

    # 左侧：8 大目录
    dirs = ["制度文件", "故障库", "点检标准", "备件管理", "台账与票样", "应急演练", "保养计划", "培训材料"]
    for i, d in enumerate(dirs):
        card(ax, 2, 71 - i * 7.4, 15, 6.0, d, COLORS["blue"], fontsize=9.0)
    card(ax, 2, 80, 15, 7, "源资产 8 目录\n17 份 Markdown", COLORS["navy"], fontsize=9.2, bold=True)

    # 中间：流水线
    stages = [
        ("MinerU / TextLoader\n版面与表格解析", 24, 72),
        ("工业锚点分块\n按案例/按标题/按行", 24, 55),
        ("元数据打标\n文档/章节/设备/代码", 24, 38),
    ]
    for t, x, y in stages:
        card(ax, x, y, 22, 11, t, COLORS["cyan"], fontsize=9.4)
    arrow(ax, (17.5, 76), (24, 77), color=COLORS["cyan"], lw=1.5)
    arrow(ax, (35, 72), (35, 66), color=COLORS["cyan"], lw=1.5)
    arrow(ax, (35, 55), (35, 49), color=COLORS["cyan"], lw=1.5)

    # 右侧：双库 + 消费
    card(ax, 54, 66, 20, 12, "向量库\n1024 维 + HNSW\n余弦相似度", COLORS["purple"], fontsize=9.6)
    card(ax, 54, 46, 20, 12, "知识图谱\nNeo4j 五元组\n故障-报警-原因-方案-备件", COLORS["purple"], fontsize=9.6)
    arrow(ax, (46, 77), (54, 72), color=COLORS["cyan"], lw=1.5)
    arrow(ax, (46, 44), (54, 52), color=COLORS["cyan"], lw=1.5)

    card(ax, 79, 66, 18, 12, "混合检索\nDense+BM25+RRF", COLORS["blue"], fontsize=9.6)
    card(ax, 79, 46, 18, 12, "图谱多跳推理\n报警码 → 根因", COLORS["blue"], fontsize=9.6)
    card(ax, 79, 24, 18, 14, "诊断 Agent\n6 要素 JSON", COLORS["green"], fontsize=10, bold=True)
    arrow(ax, (74, 72), (79, 72), color=COLORS["blue"], lw=1.5)
    arrow(ax, (74, 52), (79, 52), color=COLORS["blue"], lw=1.5)
    arrow(ax, (88, 66), (88, 60), color=COLORS["blue"], lw=1.5)
    arrow(ax, (88, 46), (88, 38), color=COLORS["blue"], lw=1.5)

    # 底部：台账/票样 → Mock 数据库；SCADA 点表 → 工具调用
    card(ax, 2, 6, 32, 12, "台账 / 票样 / 备件表\n→ ERP 备件与 EAM 工单 Mock 数据底座", COLORS["grey"], fontsize=9.0)
    card(ax, 38, 6, 28, 12, "SCADA 点表\n三相电流 / 母线电压 / 频率 / IGBT 温度", COLORS["grey"], fontsize=9.0)
    arrow(ax, (34, 12), (42, 38), color=COLORS["grey"], lw=1.2, rad=0.12, ls="--")
    arrow(ax, (66, 12), (82, 24), color=COLORS["grey"], lw=1.2, rad=-0.1, ls="--")
    note(ax, 2, 2.0, "口径界定：教学用 17 份文档用于跑通全链路；母胎 12,000 份为真实规模，接入方式与字段口径完全一致，仅规模与来源系统不同。",
         fontsize=9.0)
    save(fig, os.path.join(OUT, "05_数据资产与知识流水线图.png"))


def fig6_sequence():
    """图6：诊断闭环接口时序图（技师 → Agent → SCADA/ERP/EAM）。"""
    fig, ax = new_canvas(16, 9.5)
    title(ax, "诊断闭环接口时序图：一次“变频器 ERR04 过流”从提问到派工",
          "验证点：认证生命周期、点值质量位、告警检索、备件红线、6 要素派工契约")

    actors = [("一线技师", 8), ("诊断 Agent", 30), ("Scada-LTS", 52), ("ERP 备件", 72), ("EAM 派工", 90)]
    for name, x in actors:
        card(ax, x - 8, 84, 16, 7, name, COLORS["navy"], fontsize=9.8, bold=True)
        ax.plot([x, x], [8, 84], color="#C7D2DE", lw=1.0, ls="--", zorder=0)

    msgs = [
        (0, 8, 30, "① POST /api/login（Basic Auth）→ JSESSIONID", COLORS["blue"]),
        (-6.5, 30, 52, "② GET /api/point_value/getValue/DP_INVERTER_01_TEMP", COLORS["cyan"]),
        (-13, 52, 30, "③ 返回 88℃ + 质量位 GOOD + 时间戳", COLORS["cyan"]),
        (-19.5, 30, 72, "④ GET /api/erp/v1/spare/stock?part_no=SP-INV-IGBT-03", COLORS["green"]),
        (-26, 72, 30, "⑤ 本地 1 / 安全线 1 → 触发缺件预警", COLORS["orange"]),
        (-32.5, 30, 90, "⑥ POST /api/eam/v1/workorder/create_and_dispatch", COLORS["purple"]),
        (-39, 90, 30, "⑦ 工单号 WO-2025-1127-001 + 派工技师", COLORS["purple"]),
        (-45.5, 30, 8, "⑧ 6 要素诊断 + LOTO 步骤置顶 + 备件预警", COLORS["orange"]),
    ]
    for y, x1, x2, text, color in msgs:
        arrow(ax, (x1, 68 + y), (x2, 68 + y), color=color, lw=1.5)
        ax.text((x1 + x2) / 2, 69.6 + y, text, ha="center", va="bottom", fontsize=8.2, color=color)

    note(ax, 50, 12.5, "关键约束：置信度 <0.75 → EAM 返回“待专家审核”而非直接派工；备件 local_stock<=0 且 is_shortage=true → 工单标记备件缺失并生成跨仓调拨草稿。",
         fontsize=8.8, ha="center")
    save(fig, os.path.join(OUT, "06_诊断闭环接口时序图.png"))


if __name__ == "__main__":
    fig4_langgraph()
    fig5_pipeline()
    fig6_sequence()
