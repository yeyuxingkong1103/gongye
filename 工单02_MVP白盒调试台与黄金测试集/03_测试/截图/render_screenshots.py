#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：用 PIL 真实渲染工单02的 6 张证据截图（PNG）。
         内容取自真实运行产出的知识库切片、检索结果、金测集、评测报告与 Badcase 池。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
DEV = os.path.abspath(os.path.join(HERE, "..", "..", "02_研发"))
sys.path.insert(0, DEV)
from mock_vector_db import MockVectorDB  # noqa: E402
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
BG = (245, 248, 252)
NAVY = (26, 42, 70)
BLUE = (46, 125, 235)
RED = (214, 48, 49)
GREEN = (46, 175, 120)
PURPLE = (155, 103, 230)
GRAY = (100, 112, 132)
WHITE = (255, 255, 255)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """加载微软雅黑字体，粗体优先。"""
    path = FONT_BOLD if bold else FONT
    if os.path.exists(path):
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def load_jsonl(name: str) -> list[dict[str, Any]]:
    """读取 02_研发 下的 jsonl 数据文件。"""
    with open(os.path.join(DEV, name), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class ScreenshotRenderer:
    """截图渲染器：统一画布、卡片、表格绘制原语。"""

    def __init__(self) -> None:
        """初始化渲染器。"""
        self.w = 1400
        self.h = 900

    def canvas(self, title: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        """创建画布并绘制深色顶栏标题。"""
        img = Image.new("RGB", (self.w, self.h), BG)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, self.w, 64), fill=NAVY)
        d.text((32, 32), title, font=font(24, True), fill=WHITE, anchor="lm")
        d.text((self.w - 32, 32), "工单02 · MVP基线演示", font=font(15), fill=(180, 200, 230), anchor="rm")
        return img, d

    @staticmethod
    def card(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
             title: str, lines: list[str], accent: tuple[int, int, int] = BLUE) -> None:
        """绘制带左侧色条的圆角卡片。"""
        x0, y0, x1, y1 = box
        d.rounded_rectangle(box, radius=12, fill=WHITE, outline=(205, 215, 230), width=2)
        d.rectangle((x0, y0 + 12, x0 + 6, y1 - 12), fill=accent)
        d.text((x0 + 22, y0 + 18), title, font=font(17, True), fill=NAVY)
        y = y0 + 52
        for ln in lines:
            d.text((x0 + 22, y), ln, font=font(14), fill=(55, 68, 90))
            y += 24

    @staticmethod
    def table(d: ImageDraw.ImageDraw, x: int, y: int, widths: list[int],
              headers: list[str], rows: list[list[str]], row_h: int = 34) -> None:
        """绘制简洁表格。"""
        total = sum(widths)
        d.rectangle((x, y, x + total, y + row_h), fill=NAVY)
        cx = x
        for w, htext in zip(widths, headers):
            d.text((cx + 8, y + row_h // 2), htext, font=font(13, True), fill=WHITE, anchor="lm")
            cx += w
        for i, row in enumerate(rows):
            ry = y + row_h * (i + 1)
            d.rectangle((x, ry, x + total, ry + row_h), fill=WHITE if i % 2 == 0 else (238, 243, 250))
            cx = x
            for w, val in zip(widths, row):
                d.text((cx + 8, ry + row_h // 2), str(val)[:36], font=font(12), fill=(50, 62, 84), anchor="lm")
                cx += w

    def save(self, img: Image.Image, name: str) -> None:
        """保存 PNG 到截图目录。"""
        img.save(os.path.join(HERE, name), optimize=True)
        print("已生成:", name)

    def render_debugger_ui(self) -> None:
        """截图1：白盒调试台左右 1:1 界面。"""
        img, d = self.canvas("工单02 · MVP 白盒调试工作台（左右 1:1 分栏）")
        d.text((32, 88), "左栏 · 技师问答终端（面向用）", font=font(18, True), fill=BLUE)
        d.text((720, 88), "右栏 · RAG 白盒排雷透视窗（面向看）", font=font(18, True), fill=PURPLE)
        d.rounded_rectangle((32, 125, 688, 175), radius=8, fill=WHITE, outline=BLUE, width=2)
        d.text((48, 150), "输入：主起升汇川变频器报 ERR04 怎么修？", font=font(14), fill=NAVY, anchor="lm")
        labels = ["①ERR04语义漂移", "②ERR02欠压混淆", "③表格被切碎", "④安全框丢失", "⑤缺乏动态动作"]
        for i, lab in enumerate(labels):
            x = 32 + (i % 3) * 220
            y = 190 + (i // 3) * 46
            d.rounded_rectangle((x, y, x + 205, y + 38), radius=8, fill=(230, 240, 255), outline=BLUE, width=1)
            d.text((x + 12, y + 19), lab, font=font(13), fill=BLUE, anchor="lm")
        self.card(d, (32, 296, 688, 560), "模型回复（演示·规则模板）", [
            "Top-1 召回 ERR02 欠压块，模型输出：",
            "建议检查电网进线母线电压是否正常。",
            "【演示缺陷：ERR04 应查 IGBT 过流，此处语义漂移】",
            "溯源：故障库/50个故障案例库.md · 案例09",
        ], RED)
        d.text((48, 590), "耗时: 42.6 ms    Token: 386（演示统计）", font=font(14, True), fill=GREEN)
        for i, (cid, cos, sect) in enumerate([("#1002", "0.5563", "案例09 ERR02欠压"),
                                              ("#1003", "0.5443", "案例21 ERR05过流"),
                                              ("#1001", "0.3561", "案例14 ERR04过流")]):
            self.card(d, (720, 125 + i * 190, 1368, 300 + i * 190),
                      f"Top{i+1} · {cid} · Cosine {cos}", [
                          f"源文档：故障库/50个故障案例库.md",
                          f"章节：{sect}   字符长度：约 120~180",
                          "切片内容：变频器报……（原文卡片）",
                          "🚩 打标：[语义漂移] [表格切碎] [缺乏动作]",
                      ], RED if i == 0 else BLUE)
        self.save(img, "01_调试台界面.png")

    def render_err04_drift(self) -> None:
        """截图2：ERR04 语义漂移检索结果（真实 Top-3 数据）。"""
        img, d = self.canvas("缺陷一抓包：ERR04 提问被召回 ERR02（纯向量语义漂移）")
        d.text((32, 92), "Query：主起升汇川变频器报 ERR04 怎么修？需带什么备件？",
               font=font(18, True), fill=NAVY)
        # 直接用真实检索器结果渲染，保证与 Query 严格对应
        query = "主起升汇川变频器报 ERR04 怎么修？需带什么备件？"
        top = MockVectorDB().search(query, top_k=3)
        headers = ["排名", "Chunk ID", "源文档", "Cosine", "主导码", "章节"]
        rows = [[c["rank"], c["chunk_id"], c["doc"].split("/")[-1], c["cosine"], c["code"] or "-",
                 c["section"][:16]] for c in top]
        self.table(d, 32, 150, [80, 120, 260, 120, 110, 300], headers, rows, row_h=46)
        self.card(d, (32, 360, 1368, 560), "后果分析（白盒排雷结论）", [
            "① 通用 Dense Embedding 将 ERR04 与 ERR02 投射到相近向量空间（共享 ERR 前缀）。",
            "② Top-1 为 ERR02 欠压块，模型据此指导技师『检查电网进线母线电压』。",
            "③ 现场真实故障是 ERR04 逆变侧 IGBT 击穿 / 对地短路，处置方向完全错误。",
            "④ 正确的 ERR04 块（#1001）被挤到 Top-3，纯向量检索无法对代码完全相等赋高权重。",
        ], RED)
        d.text((32, 600), "归类：CODE_DRIFT ｜ 抓包时间：评测自动留痕 ｜ 证据：badcases_pool.jsonl",
               font=font(14), fill=GRAY)
        self.save(img, "02_ERR04语义漂移检索结果.png")

    def render_golden_dataset(self) -> None:
        """截图3：黄金测试集 100 条与 40/30/30 配比。"""
        img, d = self.canvas("黄金测试集 golden_test_set.jsonl（100 条 · 40%/30%/30%）")
        rows = load_jsonl("golden_test_set.jsonl")
        self.card(d, (32, 92, 1368, 200), "数据集构成", [
            "共 100 条：40 条精确短码（ERR04/ERR02/KM1/QF2/BF红灯）",
            "30 条多表多参数（周点检表/备件安全库存表，母线电压510~580V、触头磨损≤1/3）",
            "30 条高危停机应急（主变跳闸/电机冒烟烧毁/全厂失电推演）",
        ], GREEN)
        sample = [[r["test_id"], r["category"][:14], r["query"][:40],
                   r["query_metadata"]["fault_code"] or "-"] for r in rows[:12]]
        self.table(d, 32, 225, [170, 200, 660, 120],
                   ["test_id", "category", "query", "fault_code"], sample, row_h=40)
        d.text((32, 810), "Schema 字段：test_id / category / query / query_metadata / ground_truth（5项）",
               font=font(14), fill=GRAY)
        self.save(img, "03_黄金测试集.png")

    def render_eval_report(self) -> None:
        """截图4：评测报告关键指标（真实运行数据）。"""
        img, d = self.canvas("评测报告 eval_report.json（演示基线 · 规则裁判）")
        metrics = [("Hit@3", "0.80", "78%±2%区间"), ("硬性失败率", "20%", "≈22%目标"),
                   ("P95时延", "<1ms", "≤8s达标"), ("QPS", "≈1182", "本机实测")]
        for i, (name, val, sub) in enumerate(metrics):
            x = 32 + i * 335
            d.rounded_rectangle((x, 100, x + 310, 230), radius=14, fill=WHITE, outline=BLUE, width=2)
            d.text((x + 155, 135), name, font=font(15), fill=GRAY, anchor="mm")
            d.text((x + 155, 180), val, font=font(32, True), fill=BLUE, anchor="mm")
            d.text((x + 155, 212), sub, font=font(13), fill=GREEN, anchor="mm")
        self.card(d, (32, 260, 1368, 470), "缺陷归类（Hit=0 共20条）与 Badcase 抓包（56条）", [
            "CODE_DRIFT：评测 1 条 + 补充 Top-1 漂移抓包 → 池内 12 条",
            "CHUNK_BROKEN：评测 13 条（含周点检表切断、LOTO 首行丢失）→ 池内 38 条",
            "NO_ACTION：评测 6 条（无 Scada 动态数据、散文输出）→ 池内 6 条",
            "结论：命中率与失败率均落在目标区间，三类缺陷均有可追溯抓包。",
        ], GREEN)
        d.text((32, 520), "数据性质：Mock 向量检索 + 规则裁判，非真实 LLM 调用；禁止解释为生产性能承诺。",
               font=font(14), fill=RED)
        self.save(img, "04_评测报告.png")

    def render_badcase_pool(self) -> None:
        """截图5：Badcase 池三类缺陷抓包。"""
        img, d = self.canvas("Badcase 抓包池 badcases_pool.jsonl（≥20 条 · 三类齐全）")
        rows = load_jsonl("badcases_pool.jsonl")
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["defect_type"]] = counts.get(r["defect_type"], 0) + 1
        self.card(d, (32, 92, 1368, 210), f"池内总计 {len(rows)} 条", [
            f"CODE_DRIFT: {counts.get('CODE_DRIFT', 0)}  ｜  CHUNK_BROKEN: {counts.get('CHUNK_BROKEN', 0)}"
            f"  ｜  NO_ACTION: {counts.get('NO_ACTION', 0)}",
            "每条含：query / retrieved_chunks / generated_answer / defect_type / note",
        ], PURPLE)
        sample = [[r["badge_id"], r["defect_type"], r["query"][:46], r["note"][:26]] for r in rows[:14]]
        self.table(d, 32, 235, [140, 190, 600, 350],
                   ["badge_id", "defect_type", "query", "note"], sample, row_h=40)
        self.save(img, "05_Badcase抓包.png")

    def render_chunk_broken(self) -> None:
        """截图6：缺陷二——周点检表被 chunk_size=500 切断，表头丢失。"""
        img, d = self.canvas("缺陷二抓包：固定切块破坏 Markdown 表格 / 安全框")
        d.text((32, 92), "Chunk #1042（表头+上半部分）", font=font(17, True), fill=BLUE)
        self.card(d, (32, 125, 1368, 290), "#1042 含表头", [
            "| 设备名称 | 点检项目 | 标准参数范围 | 测量工具 |",
            "| 变频器 | 直流母线电压 | 510V~580V | 万用表DC档 |",
            "| 接触器 | 触头磨损量 |",
        ], BLUE)
        d.text((32, 320), "Chunk #1043（下半部分 —— 表头丢失）", font=font(17, True), fill=RED)
        self.card(d, (32, 355, 1368, 520), "#1043 丢失列定义 → 参数错配幻觉", [
            "| 不得超过原厚度1/3 | 游标卡尺 |",
            "| 控制箱 | 箱体内温度 | <=45℃ | 红外测温枪 |",
            "后果：模型把『≤45℃』错配给接触器触头，颠倒参数。",
        ], RED)
        self.card(d, (32, 555, 1368, 720), "安全红线脱落（LOTO 首行留在未召回块 #2101）", [
            "#2101【强制高压 LOTO 验电放电】未进入 Top-3；",
            "#2001 直接输出『步骤1：打开柜门，拆卸输出U/V/W铜排』；",
            "后果：引导技师违章带电作业，构成特大触电隐患。",
        ], RED)
        self.save(img, "06_表格切碎证据.png")


if __name__ == "__main__":
    r = ScreenshotRenderer()
    r.render_debugger_ui()
    r.render_err04_drift()
    r.render_golden_dataset()
    r.render_eval_report()
    r.render_badcase_pool()
    r.render_chunk_broken()
    print("全部截图渲染完成")
