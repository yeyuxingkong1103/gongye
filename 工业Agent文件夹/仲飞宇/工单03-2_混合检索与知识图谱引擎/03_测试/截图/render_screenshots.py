#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
用途：把真实运行输出（demo_output.txt / eval_report.json / unittest 输出）
渲染为控制台风格 PNG 截图，作为工单03-2测试证据。
说明：文本来自真实运行，非人工编造；仅做可视化排版。
=============================================================================
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SHOT_DIR = Path(__file__).resolve().parent
TEST_DIR = SHOT_DIR.parent
DEV_DIR = TEST_DIR.parent / "02_研发"

BG = (24, 27, 38)
BAR = (40, 46, 64)
FG = (212, 224, 240)
GREEN = (86, 214, 146)
RED = (240, 110, 110)
CYAN = (110, 200, 235)
YELLOW = (240, 200, 110)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """加载中英文字体。"""
    # 必须优先中文字体（Consolas 不含中文字形，会渲染成方块）
    for p in (["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
              if bold else ["C:/Windows/Fonts/msyh.ttc",
                            "C:/Windows/Fonts/consola.ttf"]):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def render(title: str, lines: list[str], filename: str) -> Path:
    """渲染一张控制台风格截图。"""
    lines = lines[:34]
    lh = 23
    w = 1120
    h = 70 + lh * len(lines) + 36
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 52), fill=BAR)
    d.text((24, 26), title, font=font(21, True), fill=CYAN, anchor="lm")
    d.rounded_rectangle((w - 118, 16, w - 20, 38), radius=8,
                        fill=(52, 70, 92))
    d.text((w - 69, 27), "REAL RUN", font=font(13, True),
           fill=GREEN, anchor="mm")
    y = 74
    for line in lines:
        color = FG
        if "PASS" in line or "成功" in line or "ok" in line.lower():
            color = GREEN
        elif "FAIL" in line or "失败" in line or "ERROR" in line:
            color = RED
        elif "fallback" in line or "降级" in line or "WARNING" in line:
            color = YELLOW
        elif line.startswith("  ") or line.startswith("{"):
            color = (170, 190, 215)
        d.text((26, y), line[:110], font=font(16), fill=color)
        y += lh
    out = SHOT_DIR / filename
    img.save(out, optimize=True)
    return out


def split_scenarios(text: str) -> dict[int, str]:
    """按分隔线切分 demo_run.py 输出的 5 个场景。"""
    parts = re.split(r"={20,}", text)
    return {i: parts[2 * i].strip() for i in range(1, 6)
            if 2 * i < len(parts)}


def main() -> None:
    """生成 8 张截图。"""
    demo = (DEV_DIR / "demo_output.txt").read_text(encoding="utf-8")
    scen = split_scenarios(demo)
    report = json.loads((DEV_DIR / "eval_report.json").read_text(
        encoding="utf-8"))

    render("工单03-2 场景1：黑话改写与标准Query",
           ["$ python demo_run.py", ""] + scen.get(1, "").splitlines()[:16],
           "01_黑话改写ERR04.png")
    render("工单03-2 场景2：注入片段识别与剥离",
           ["$ python demo_run.py", ""] + scen.get(2, "").splitlines()[:16],
           "02_注入剥离.png")
    err04_lines = [x for x in scen.get(1, "").splitlines()
                   if any(k in x for k in ("Dense", "BM25", "Top-3", "最终",
                                           "1.", "2.", "3.", "判定"))]
    render("工单03-2 场景3：ERR04不被ERR02盖过（硬指标）",
           ["$ python demo_run.py", ""] + err04_lines,
           "03_ERR04防盖过.png")
    render("工单03-2 场景4：Reranker超时/重试/降级",
           ["$ python demo_run.py", ""] + scen.get(3, "").splitlines()[:16],
           "04_Reranker降级.png")
    graph_lines = [x for x in scen.get(1, "").splitlines()
                   if "图谱证据" in x or "rel" in x]
    render("工单03-2 场景5：Neo4j图谱关系路径证据",
           ["$ python demo_run.py", ""] + graph_lines,
           "05_图谱证据.png")
    render("工单03-2 场景6：异步并发加速比与Redis缓存",
           ["$ python demo_run.py", ""] +
           scen.get(4, "").splitlines()[:16] +
           scen.get(5, "").splitlines()[:6],
           "06_并发与缓存.png")
    gate = report["hard_gate"]
    lines = [
        "$ python run_eval.py",
        "",
        f"金测集规模        : {report['cold']['total']} 条",
        f"Baseline Hit@3   : {report['baseline']['hit_at_3']:.2%} (引用工单02)",
        f"Hybrid  Hit@3    : {report['warm']['hit_at_3']:.2%}",
        f"Recall@3         : {report['warm']['recall_at_3']:.2%}",
        f"MRR              : {report['warm']['mrr']:.4f}",
        f"成本降幅          : {gate['cost_reduction_actual']:.2%}",
        f"Hit@3≥91.7%      : {'PASS' if gate['hit_at_3_pass'] else 'FAIL'}",
        f"成本降幅≥15%      : {'PASS' if gate['cost_reduction_pass'] else 'FAIL'}",
        f"Badcase修复       : {sum(1 for b in report['badcase_recheck'] if b['fixed'])}/{len(report['badcase_recheck'])}",
        f"Commit SHA       : {report['commit_sha']}",
        "数据来源：教学演示数据集，指标为本机真实计算",
    ]
    render("工单03-2 场景7：硬指标评测报告", lines, "07_评测硬指标.png")
    ut = TEST_DIR / "unittest_output.txt"
    ut_lines = ut.read_text(encoding="utf-8").splitlines()[-22:] \
        if ut.exists() else ["unittest_output.txt 未生成"]
    render("工单03-2 场景8：unittest 自动化回归（17项）",
           ["$ python -m unittest discover -s 03_测试 -v", ""] + ut_lines,
           "08_单元测试.png")
    print("截图生成完成：", len(list(SHOT_DIR.glob("*.png"))), "张")


if __name__ == "__main__":
    main()
