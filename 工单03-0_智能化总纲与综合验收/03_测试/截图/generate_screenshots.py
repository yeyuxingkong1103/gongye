#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：把真实运行结果（控制台/报告/unittest输出）渲染为 PNG 证据截图
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：截图内容全部来自本机真实运行，未手工编造业务数据。
=============================================================================
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "03_测试", "截图")
RD_DIR = os.path.join(ROOT, "02_研发")
TEST_DIR = os.path.join(ROOT, "03_测试")


class ScreenshotRenderer:
    """终端风格截图渲染器：将文本行渲染成带标题栏的 PNG。"""

    def __init__(self, out_dir: str) -> None:
        """初始化渲染器，加载中文字体。"""
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.font = self._load_font(17)
        self.title_font = self._load_font(20, bold=True)

    @staticmethod
    def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        """优先加载微软雅黑，回退黑体/默认字体。"""
        candidates = [
            "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
        ]
        for path in candidates:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    def render(self, filename: str, title: str, lines: list[str]) -> str:
        """渲染文本为 PNG，返回生成路径。超长文本自动截断并标注省略。"""
        max_lines = 46
        shown = lines[:max_lines]
        if len(lines) > max_lines:
            shown.append(f"...（省略 {len(lines) - max_lines} 行，完整输出见控制台）")
        width = 1180
        line_h = 25
        top = 74
        height = top + len(shown) * line_h + 34
        img = Image.new("RGB", (width, height), (18, 22, 30))
        draw = ImageDraw.Draw(img)
        # 标题栏
        draw.rectangle((0, 0, width, 48), fill=(32, 44, 66))
        draw.text((20, 14), title, font=self.title_font, fill=(235, 242, 252))
        draw.text((width - 180, 16), "MOCK / 本地实测", font=self.font, fill=(120, 190, 220))
        # 逐行渲染（依据关键字着色）
        y = top - 10
        for line in shown:
            color = (200, 214, 232)
            if "PASS" in line or "ok" in line or "通过" in line:
                color = (110, 220, 150)
            elif "VETO" in line or "FAIL" in line or "不通过" in line or "触发" in line:
                color = (255, 130, 130)
            elif line.startswith("#") or line.startswith("==="):
                color = (130, 180, 255)
            draw.text((20, y), line[:110], font=self.font, fill=color)
            y += line_h
        path = os.path.join(self.out_dir, filename)
        img.save(path, optimize=True)
        return path


def _run(cmd: list[str], cwd: str) -> list[str]:
    """执行真实命令并合并 stdout/stderr 为行列表。"""
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    return (proc.stdout + proc.stderr).splitlines()


def main() -> None:
    """生成五张截图：控制台、报告摘要、否决核验、注入测试、工单追溯。"""
    renderer = ScreenshotRenderer(OUT_DIR)

    demo_lines = _run([sys.executable, "demo_acceptance.py"], RD_DIR)
    renderer.render("01_端到端验收控制台.png", "工单03-0 ERR04 端到端验收控制台（真实运行）", demo_lines)

    md_path = os.path.join(TEST_DIR, "综合验收报告.md")
    with open(md_path, encoding="utf-8") as f:
        md_lines = f.read().splitlines()
    renderer.render("02_验收报告摘要.png", "端到端综合验收报告摘要（真实生成）", md_lines[:44])

    with open(os.path.join(TEST_DIR, "综合验收报告.json"), encoding="utf-8") as f:
        report: dict[str, Any] = json.load(f)
    veto_lines = ["九条一票否决核验（report.veto_report.items）", ""]
    for item in report["veto_report"]["items"]:
        veto_lines.append(
            f" [{item['item_id']}] {item['name']}: "
            f"{'PASS' if item['passed'] else 'VETO'} | {item['reason']}"
        )
    renderer.render("03_九条否决核验结果.png", "9条一票否决逐条核验结果（真实运行）", veto_lines)

    test_lines = _run([sys.executable, "-m", "unittest", "discover", "-s", "03_测试", "-v"], ROOT)
    renderer.render("04_否决项注入测试.png", "unittest 一票否决注入测试（真实运行，15项）", test_lines)

    chain_lines = ["工单追溯链路（traces[14].detail.chain）", ""]
    for trace in report["traces"]:
        if trace["action_id"] == 14:
            for node in trace["detail"]["chain"]:
                chain_lines.append(
                    f" {node['status']:<14} | ts={node['ts']} | operator={node['operator']}"
                )
            chain_lines.append("")
            chain_lines.append(f" trace_id={trace['trace_id']}")
            chain_lines.append(f" data_source={trace['data_source']} | is_mock={trace['is_mock']}")
    renderer.render("05_工单追溯链路.png", "工单创建→审批→派工→执行 全链路追溯（Mock）", chain_lines)

    print("截图生成完成：")
    for name in sorted(os.listdir(OUT_DIR)):
        if name.endswith(".png"):
            print(" -", os.path.join(OUT_DIR, name))


if __name__ == "__main__":
    main()
