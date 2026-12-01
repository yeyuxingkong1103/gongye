# -*- coding: utf-8 -*-
"""
生成工单01 业务认知类示意图（第 1 组）
=====================================
产出：
    01_角色与痛点思维导图.png
    02_四大模块端到端流程图.png
    03_跨角色业务泳道图.png

运行方式：python generate_diagrams.py
依赖：matplotlib（含微软雅黑中文字体）
"""
import os
from diagram_utils import COLORS, new_canvas, title, card, arrow, lane, note, save

OUT = os.path.dirname(os.path.abspath(__file__))


def fig1_mindmap():
    """图1：母胎产品全景思维导图——角色、痛点、模块、ROI、数据、外部系统。"""
    fig, ax = new_canvas(16, 10)
    title(ax, "母胎产品全景思维导图：角色诉求 → 业务痛点 → 四大模块 → ROI 指标",
          "基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统（3 大基地 / 3.2 万台设备 / 1,400 名技师）")

    # 中心节点：产品定位
    card(ax, 35, 43, 30, 15, "母胎产品\nLLM + RAG\n故障诊断与工单管理", COLORS["navy"],
         fontsize=13, bold=True)

    # 六个一级分支：中心点、卡片、连线锚点
    branches = [
        (2, 73, 30, 18, (32, 52), COLORS["blue"],
         "① 3 类核心角色\n  · 一线运维技师 1,400 人\n  · 资深专家（平均 52 岁，3~5 年退休）\n  · 运维调度主管 / EAM 管理员"),
        (2, 12, 30, 18, (32, 48), COLORS["orange"],
         "② 4 大业务痛点\n  · 查得慢：定位 47 分钟\n  · 知识断层：老法师退休\n  · 查不准：黑话 / 短码 / 表格破碎\n  · 只聊天不执行：手工填单"),
        (68, 73, 30, 18, (65, 52), COLORS["cyan"],
         "③ 四大核心模块\n  · 多模态知识库底座\n  · 混合检索 + 知识图谱\n  · 结构化诊断 Agent\n  · 工单派工 + 数据飞轮"),
        (68, 44, 30, 16, (65, 51), COLORS["green"],
         "④ 6 大 ROI 指标\n  · 定位 47→3.2 min｜MTTR 6.8→2.6 h\n  · 独立处置率 34.2%→81%\n  · 流转 1.3d→8.1h｜复发 28%→6%"),
        (68, 12, 30, 18, (65, 48), COLORS["purple"],
         "⑤ 数据资产\n  · 8 大目录 17 份 Markdown\n  · 50 个故障案例 / 27 项备件\n  · 母胎 12,000 份历史文档"),
        (30, 1.5, 40, 11, (48, 43), COLORS["grey"],
         "⑥ 外部系统：Scada-LTS 实时点值 / 告警 · ERP 备件 · EAM 派工"),
    ]
    for x, y, w, h, anchor, color, text in branches:
        card(ax, x, y, w, h, text, color, fontsize=9.2, align="left")
        arrow(ax, anchor, (x + w / 2, y + h / 2) if x == 30 or x == 2 else (x, y + h / 2),
              color=color, lw=1.4, rad=0.05)
    save(fig, os.path.join(OUT, "01_角色与痛点思维导图.png"))


def fig2_modules():
    """图2：四大模块端到端闭环流程图（离线建库 + 在线诊断 + 数据飞轮）。"""
    fig, ax = new_canvas(16, 9)
    title(ax, "母胎产品四大核心模块端到端闭环",
          "从“人工查手册 → 电话找专家 → 手工填工单”重构为“知识底座 → 检索图谱 → 诊断 Agent → 派工飞轮”")

    card(ax, 2, 79, 96, 8, "离线链路：多格式文档（PDF / 图纸 / Excel / 工单记录）→ MinerU 版面解析 → 工业锚点分块 → 元数据打标 → 向量库 + 图谱入库",
         COLORS["navy"], fontsize=10.2, bold=True)

    mods = [
        ("模块一｜工业级多模态知识库底座", ["多格式解析（MinerU）", "工业锚点分块", "元数据打标", "向量 + 图谱双入库"], COLORS["cyan"], 2),
        ("模块二｜混合检索 + 图谱增强", ["多模态提报 / 黑话转写", "SCADA 实时参数校验", "Dense+BM25 双路召回", "RRF 重排 + Neo4j 五元组"], COLORS["blue"], 26),
        ("模块三｜结构化诊断 Agent", ["严格溯源 Prompt", "故障判断 + 置信度", "分步维修 + 安全警告", "备件 / 工时 / 等级"], COLORS["purple"], 50),
        ("模块四｜工单派工与数据飞轮", ["一键转标准工单", "ERP 备件库存联动", "智能派工 + 完工回填", "专家复核 → 脱敏回流"], COLORS["green"], 74),
    ]
    for head, steps, color, x in mods:
        card(ax, x, 62, 22, 12, head, color, fontsize=10.2, bold=True)
        for i, s in enumerate(steps):
            card(ax, x + 1, 48 - i * 8.2, 20, 6.4, s, "#FFFFFF", fontsize=9.2,
                 text_color=COLORS["navy"], lw=1.1)
        arrow(ax, (x + 11, 62), (x + 11, 54.6), color=color, lw=1.4)

    for x in (24, 48, 72):
        arrow(ax, (x, 68), (x + 2, 68), color=COLORS["navy"], lw=2.2)

    # 数据飞轮回流：沿底部走廊从右向左，避开所有卡片
    arrow(ax, (85, 17.5), (13, 17.5), color=COLORS["green"], lw=1.8, ls="--")
    note(ax, 49, 19.4, "数据飞轮：完工回填 → 专家复核 → 脱敏沉淀，回流模块一重建索引", fontsize=9,
         color=COLORS["green"], ha="center")

    roles = [(2, "一线技师\n症状 / 黑话提报"), (26, "运维调度\n审核与派工"),
             (50, "资深专家\n兜底与复核"), (74, "知识工程师\n飞轮治理")]
    for x, t in roles:
        card(ax, x, 5, 22, 8, t, COLORS["grey"], fontsize=9.6)
    note(ax, 50, 1.6, "低置信度（<0.75）自动转人工专家；高置信度（≥0.75）走自动派工；安全 LOTO 步骤强制置顶。",
         fontsize=9.2, ha="center")
    save(fig, os.path.join(OUT, "02_四大模块端到端流程图.png"))


def fig3_swimlane():
    """图3：五泳道业务闭环——技师提报 → Agent 诊断 → 系统校验 → 调度派工 → 知识回流。"""
    fig, ax = new_canvas(16, 9)
    title(ax, "跨角色业务泳道图：故障发生 → 诊断 → 派工 → 完工 → 知识回流",
          "灰色为现状人工环节；彩色为重构后由 Agent 承接的环节；虚线为数据飞轮回流")

    lanes = [("一线技师", COLORS["blue"], 76), ("诊断 Agent", COLORS["purple"], 58),
             ("SCADA / ERP / EAM", COLORS["cyan"], 40), ("调度主管 / 专家", COLORS["green"], 24),
             ("知识工程师", COLORS["navy"], 8)]
    for name, color, y in lanes:
        lane(ax, 2, y, 96, 12, name, color)

    # 一线技师
    card(ax, 16, 77.5, 14, 8, "发现报警\n拍照 + 语音提报", COLORS["orange"], fontsize=8.8)
    card(ax, 80, 77.5, 16, 8, "完工回填\n换件 / 工时 / 实测值", COLORS["blue"], fontsize=8.8)
    # 诊断 Agent
    card(ax, 16, 59.5, 13, 8, "黑话转写\n抽取设备 / 代码", COLORS["purple"], fontsize=8.6)
    card(ax, 32, 59.5, 13, 8, "混合检索 + 图谱\n召回可溯源依据", COLORS["purple"], fontsize=8.6)
    card(ax, 48, 59.5, 13, 8, "SCADA 参数\n交叉校验", COLORS["purple"], fontsize=8.6)
    card(ax, 64, 59.5, 13, 8, "输出 6 要素\n结构化诊断", COLORS["purple"], fontsize=8.6)
    card(ax, 81, 59.5, 14, 8, "置信度分流\n≥0.75 / <0.75", COLORS["orange"], fontsize=8.6)
    # 系统层
    card(ax, 32, 41.5, 15, 8, "GET /api/point_value/getValue\n母线电压 / IGBT 温度", COLORS["cyan"], fontsize=8.0)
    card(ax, 49, 41.5, 13, 8, "POST /api/events/search\n活跃告警 ERR04", COLORS["cyan"], fontsize=8.0)
    card(ax, 64, 41.5, 16, 8, "ERP 备件库存 + EAM 派工\n技能标签 / 负荷度", COLORS["cyan"], fontsize=8.0)
    # 调度层
    card(ax, 79, 25.5, 17, 8, "审核 / 专家复核\n标准工单 + 备件调拨", COLORS["green"], fontsize=8.4)
    # 知识层
    card(ax, 16, 9.5, 16, 8, "脱敏沉淀 → 知识库 + 图谱", COLORS["navy"], fontsize=8.6)

    steps = [(29, 16), (45, 32), (61, 48), (77, 64), (94.5, 81)]
    for x1, x2 in [(29, 32), (45, 48), (61, 64), (77, 81)]:
        arrow(ax, (x1, 63.5), (x2, 63.5), color=COLORS["purple"], lw=1.4)
    # 技师提报 → 黑话转写
    arrow(ax, (23, 77.5), (23, 67.5), color=COLORS["blue"], lw=1.5)
    # Agent → 系统（校验与执行）
    arrow(ax, (54, 59.5), (40, 49.5), color=COLORS["cyan"], lw=1.2, rad=0.05)
    arrow(ax, (56, 59.5), (55, 49.5), color=COLORS["cyan"], lw=1.2, rad=0.0)
    arrow(ax, (70, 59.5), (72, 49.5), color=COLORS["cyan"], lw=1.2, rad=0.0)
    # 分流 → 派工
    arrow(ax, (88, 59.5), (88, 33.5), color=COLORS["orange"], lw=1.5)
    note(ax, 89.6, 46, "≥0.75 自动派工\n<0.75 转人工", fontsize=7.8)
    # 派工 → 完工（右侧走廊 x=95）
    arrow(ax, (96, 25.5), (95, 25.5), color=COLORS["blue"], lw=1.2)
    arrow(ax, (95, 25.5), (95, 85.5), color=COLORS["blue"], lw=1.5)
    arrow(ax, (95, 85.5), (90, 85.5), color=COLORS["blue"], lw=1.5)
    # 完工 → 脱敏回流（右侧下行 + 左侧上行）
    arrow(ax, (87, 77.5), (87, 13.5), color=COLORS["navy"], lw=1.4, ls="--")
    arrow(ax, (87, 13.5), (32, 13.5), color=COLORS["navy"], lw=1.4, ls="--")
    arrow(ax, (24, 17.5), (24, 59.5), color=COLORS["navy"], lw=1.4, ls="--", rad=0.0)

    note(ax, 2, 4.2, "① 现状：翻手册 + 电话找专家（定位 47min）→ ② 重构后：30 秒内给出可溯源诊断并生成工单/备件/派工 → ③ 循环：完工数据自动回流，形成数据飞轮。",
         fontsize=8.8)
    save(fig, os.path.join(OUT, "03_跨角色业务泳道图.png"))


if __name__ == "__main__":
    fig1_mindmap()
    fig2_modules()
    fig3_swimlane()
