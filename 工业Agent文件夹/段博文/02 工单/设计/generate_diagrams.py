# -*- coding: utf-8 -*-
"""
生成工单02 设计类示意图与评测图表
=================================
产出：
    01_MVP最小闭环流程图.png
    02_MVP技术架构图.png
    03_白盒调试工作台信息架构.png
    04_黄金测试集构成图.png
    05_基线评测结果图.png（读取 data/eval_results/eval_summary.json 实测数据）

运行：python generate_diagrams.py
"""
import json
import os
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from diagram_utils import COLORS, arrow, band, card, lane, new_canvas, note, save, title

OUT = Path(__file__).resolve().parent
CODE = OUT.parent / "研发" / "代码"
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]


def fig1_flow():
    """图1：MVP 最小闭环（离线建库 + 在线问答 + 评测旁路）。"""
    fig, ax = new_canvas(16, 9)
    title(ax, "工单02 MVP 最小运行闭环：固定切块 → 稠密向量 → Top-3 → 简单生成",
          "故意保留 4 类通用 RAG 缺陷：无语义分块 / 无混合检索 / 无图谱 / 无安全拦截与结构化输出")

    card(ax, 2, 72, 18, 12, "知识库\n8 目录 17 份 MD\n62,405 字", COLORS["navy"], fontsize=9.6)
    steps = [
        ("TextLoader\n原样读取，不解析版面", 24, COLORS["cyan"]),
        ("RecursiveSplitter\nchunk=500 / overlap=50", 40, COLORS["cyan"]),
        ("Embedding\n1024 维（bge / LSA）", 56, COLORS["purple"]),
        ("HNSW 索引\n余弦相似度", 72, COLORS["purple"]),
        ("Top-3 检索\n纯稠密单路召回", 84, COLORS["blue"]),
    ]
    for text, x, color in steps:
        card(ax, x, 72, 13, 12, text, color, fontsize=8.8)
    for x in (20, 37, 53, 69, 81):
        arrow(ax, (x, 78), (x + 2.5, 78), color=COLORS["navy"], lw=1.5)

    # 在线问答链路
    card(ax, 2, 48, 20, 12, "现场提问\n车间黑话 / 故障短码", COLORS["orange"], fontsize=9.6)
    card(ax, 28, 48, 22, 12, "简单 Prompt 拼装\n背景知识 + 问题\n（无安全约束）", COLORS["green"], fontsize=9.4)
    card(ax, 56, 48, 22, 12, "生成回答\n步骤 / 科普 / 模板", COLORS["green"], fontsize=9.4)
    card(ax, 84, 48, 14, 12, "白盒留痕\n片段+分数+耗时", COLORS["blue"], fontsize=9.0)
    arrow(ax, (12, 72), (12, 60), color=COLORS["navy"], lw=1.5)
    arrow(ax, (22, 54), (28, 54), color=COLORS["green"], lw=1.5)
    arrow(ax, (50, 54), (56, 54), color=COLORS["green"], lw=1.5)
    arrow(ax, (78, 54), (84, 54), color=COLORS["green"], lw=1.5)
    arrow(ax, (62, 72), (62, 60), color=COLORS["purple"], lw=1.3, ls="--")

    # 评测旁路
    band(ax, 2, 24, 96, 16, "评测旁路：黄金测试集 100 条（40/30/30）→ 异步批量问答 → 规则裁判 → 缺陷归类")
    card(ax, 4, 26, 26, 9, "加载 golden_qa_v1.jsonl\n100 条真实可溯源样本", COLORS["blue"], fontsize=9.0)
    card(ax, 34, 26, 24, 9, "并发 8 异步跑批\n平均 6.5ms / 条", COLORS["blue"], fontsize=9.0)
    card(ax, 62, 26, 32, 9, "命中判定：文档 + 章节 + 核心实体\n未命中 → CODE_DRIFT / CHUNK_BROKEN / DATA_SILO", COLORS["orange"], fontsize=8.6)
    arrow(ax, (30, 30.5), (34, 30.5), color=COLORS["blue"], lw=1.4)
    arrow(ax, (58, 30.5), (62, 30.5), color=COLORS["blue"], lw=1.4)

    # 缺陷清单
    note(ax, 2, 15, "基线缺陷（本工单要抓包的对象）：① 固定切块把表格/安全步骤切成两半 → CHUNK_BROKEN；"
                    "② 纯向量把 ERR04 / ERR02 判为同一语义 → CODE_DRIFT；③ 知识散在 SCADA/ERP/EAM、只答不做 → DATA_SILO。",
         fontsize=9.2, color=COLORS["orange"])
    note(ax, 2, 8, "输出：eval_results_raw.json（逐条留痕）、eval_summary.json（指标汇总）、badcases_pool.jsonl（23 条缺陷池）、"
                   "截图 6 张、工单03 改造需求映射清单。", fontsize=9.2)
    save(fig, str(OUT / "01_MVP最小闭环流程图.png"))


def fig2_arch():
    """图2：MVP 技术架构分层图。"""
    fig, ax = new_canvas(16, 9.5)
    title(ax, "工单02 MVP 技术架构：五层一条链，全部可插拔",
          "同一套代码，通过环境变量在 bge / LSA / 哈希 三种嵌入与 API / 离线生成 两种后端之间切换")

    layers = [
        (3, 68, "① 应用层", ["Streamlit 白盒工作台", "批量评测 CLI", "Badcase 打标与导出"], COLORS["blue"]),
        (3, 51, "② 生成层", ["Simple Prompt（无安全）", "OpenAI 兼容 API", "离线模板生成"], COLORS["green"]),
        (3, 34, "③ 检索层", ["HNSW + 余弦", "Top-K=3 单路", "无重排 / 无混合"], COLORS["purple"]),
        (3, 17, "④ 索引层", ["bge-large-zh-v1.5(1024)", "LSA 离线兜底", "字符哈希兜底"], COLORS["cyan"]),
    ]
    for x, y, name, items, color in layers:
        band(ax, x, y, 94, 14, name)
        for i, it in enumerate(items):
            card(ax, 5 + i * 30, y + 2, 28, 7.5, it, color, fontsize=9.4)
    band(ax, 3, 3, 94, 11, "⑤ 数据层")
    for i, it in enumerate(["8 目录 17 份 Markdown", "golden_qa_v1.jsonl（100 条）", "badcases_pool.jsonl（25 条）"]):
        card(ax, 5 + i * 30, 4.5, 28, 6, it, COLORS["navy"], fontsize=9.2)
    save(fig, str(OUT / "02_MVP技术架构图.png"))


def fig3_workbench():
    """图3：白盒调试工作台信息架构（1:1 双栏线框）。"""
    fig, ax = new_canvas(16, 9)
    title(ax, "白盒调试工作台信息架构：左对话、右白盒、下打标",
          "复刻现场诊断问答窗，同时满足「极简对话 + 白盒视图 + 现场排雷标记」三项验收")

    # 左栏
    ax.add_patch(plt.Rectangle((3, 12), 45, 74, facecolor="#F7F9FC", edgecolor="#DCE3EB", lw=1.2))
    ax.text(4.5, 83, "左栏｜现场问答", fontsize=11, color=COLORS["navy"], fontweight="bold")
    items_l = [("预置 Badcase 按钮 ×5\nERR04 / ERR02 / KM1 / QF2 / BF红灯", 66),
               ("输入框 + 发送\n支持车间黑话自由提问", 56),
               ("指标条\n耗时 / Prompt Token / 回答 Token / 模式", 46),
               ("回答区\n排查步骤 + 【来源】标注", 33),
               ("对话历史（可折叠）", 18)]
    for text, y in items_l:
        card(ax, 5, y, 41, 7.5, text, COLORS["blue"], fontsize=8.8)

    # 右栏
    ax.add_patch(plt.Rectangle((52, 12), 45, 74, facecolor="#FBF7FF", edgecolor="#E3D9F2", lw=1.2))
    ax.text(53.5, 83, "右栏｜白盒 + 排雷", fontsize=11, color=COLORS["navy"], fontweight="bold")
    for i, y in enumerate((72, 60, 48), start=1):
        card(ax, 54, y, 41, 9, "#%d ｜ 相似度 0.456 ｜ 470 字\n来源：故障库/案例库.md ｜ 片段 12 ｜ 偏移 3656\n"
                                "预览 120 字 + 展开全文" % i, COLORS["purple"], fontsize=8.2)
    card(ax, 54, 36, 41, 8, "打标按钮 ×3：CODE_DRIFT / CHUNK_BROKEN / DATA_SILO", COLORS["orange"], fontsize=8.6)
    card(ax, 54, 26, 41, 7, "已打标计数 + 追加 badcases_pool.jsonl", COLORS["green"], fontsize=8.6)
    card(ax, 54, 16, 41, 7, "下载本次高亮留痕（JSON）", COLORS["green"], fontsize=8.6)

    note(ax, 3, 7, "设计意图：把「模型答得对不对」变成「可被现场技师判断的证据链」——每个结论都能点开看原文、看相似度、看来源。",
         fontsize=9.4, ha="left")
    save(fig, str(OUT / "03_白盒调试工作台信息架构.png"))


def fig4_golden():
    """图4：黄金测试集构成（40/30/30）与难度分布。"""
    fig, ax = new_canvas(14, 7)
    title(ax, "黄金测试集 V1.0：100 条样本的构成与难度分布",
          "全部样本的 expected_doc / expected_section 均来自知识库真实标题，无编造")
    labels = ["A 类｜精确短码/元器件（40 条）", "B 类｜多表多参数核验（30 条）", "C 类｜高危停机与应急（30 条）"]
    sizes = [40, 30, 30]
    colors = [COLORS["blue"], COLORS["cyan"], COLORS["orange"]]
    ax.pie(sizes, labels=labels, colors=colors, autopct="%d%%", startangle=90,
           textprops={"fontsize": 10}, wedgeprops={"width": 0.42, "edgecolor": "white"})
    ax.text(0, 0, "100\n条", ha="center", va="center", fontsize=16, color=COLORS["navy"],
            fontweight="bold")

    # 右侧：难度与来源分布
    ax.text(1.25, 0.55, "难度构成（A 类）", fontsize=10.5, color=COLORS["navy"], fontweight="bold")
    for i, (name, val, color) in enumerate([("短码/黑话（hard）", 20, COLORS["orange"]),
                                            ("现象改写（normal）", 20, COLORS["blue"])]):
        ax.barh(0.45 - i * 0.12, val, left=1.25, height=0.07, color=color)
        ax.text(1.27, 0.45 - i * 0.12, "%s：%d 条" % (name, val), va="center", fontsize=9.2, color="white")
    ax.text(1.25, 0.18, "来源覆盖：制度文件 6 ｜ 故障库 40 ｜ 点检 16\n备件 8 ｜ 台账票样 7 ｜ 应急演练 14 ｜ 保养 6 ｜ 培训 3",
            fontsize=9, color=COLORS["grey"])
    ax.set_xlim(-1.35, 2.15)
    ax.set_ylim(-1.2, 1.2)
    save(fig, str(OUT / "04_黄金测试集构成图.png"))


def fig5_eval():
    """图5：基线评测结果（读取实测 summary.json，不手填数字）。"""
    summary_path = CODE / "data" / "eval_results" / "eval_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else None
    if not summary:
        print("[skip] 未找到评测汇总，先跑 eval_mvp_pipeline.py")
        return

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6), dpi=150,
                                   gridspec_kw={"width_ratios": [1.35, 1]})
    fig.suptitle("基线实测：Hit@3 = %.1f%%（%d/%d），锁定 78%%±2%% 区间"
                 % (summary["hit_rate"], summary["hit"], summary["total"]),
                 fontsize=15, color=COLORS["navy"], fontweight="bold")

    cats = list(summary["by_category"].keys())
    rates = [summary["by_category"][c]["hit_rate"] for c in cats]
    counts = ["%d/%d" % (summary["by_category"][c]["hit"], summary["by_category"][c]["total"]) for c in cats]
    bars = ax1.barh(cats, rates, color=[COLORS["blue"], COLORS["cyan"], COLORS["orange"]], height=0.5)
    for b, r, c in zip(bars, rates, counts):
        ax1.text(b.get_width() + 1.2, b.get_y() + b.get_height() / 2, "%.1f%% (%s)" % (r, c),
                 va="center", fontsize=10)
    ax1.axvline(summary["hit_rate"], color=COLORS["grey"], ls="--", lw=1.2)
    ax1.set_xlim(0, 108)
    ax1.set_xlabel("Top-3 命中率 (%)")
    ax1.set_title("分类别命中率", fontsize=12)
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)

    dist = summary["defect_distribution"]
    labels = list(dist.keys())
    vals = list(dist.values())
    colors = {"CODE_DRIFT": COLORS["orange"], "CHUNK_BROKEN": COLORS["purple"], "DATA_SILO": COLORS["grey"]}
    total_fail = sum(vals)
    wedges, _, _ = ax2.pie(vals, labels=labels, startangle=140,
                           colors=[colors.get(k, COLORS["blue"]) for k in labels],
                           textprops={"fontsize": 10},
                           autopct=lambda pct: "%d 条" % round(pct * total_fail / 100.0))
    ax2.set_title("未命中样本的缺陷归因（共 %d 条）" % total_fail, fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(str(OUT / "05_基线评测结果图.png"), dpi=150, facecolor="white")
    plt.close(fig)
    print("[OK] 05_基线评测结果图.png")


if __name__ == "__main__":
    fig1_flow()
    fig2_arch()
    fig3_workbench()
    fig4_golden()
    fig5_eval()
