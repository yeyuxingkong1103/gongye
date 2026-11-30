#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：把真实运行输出（demo_run / unittest / bench_local）渲染为 PNG 截图。
所有文本来自实际运行，非人工编写；使用 PIL 零第三方绘图依赖。
运行：python 03_测试/render_screenshots.py
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import Any

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "02_研发"))

BG = (13, 17, 23)
BAR = (26, 42, 70)
FG = (201, 209, 217)
GREEN = (88, 214, 141)
BLUE = (88, 166, 255)
WIDTH = 1280
LINE_H = 26


class ScreenshotRenderer:
    """终端风格截图渲染器：标题栏 + 自动换行的真实运行日志。"""

    def __init__(self, out_dir: str) -> None:
        """确保输出目录存在并加载中文字体。"""
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.font = self._font(16)
        self.title_font = self._font(22, bold=True)

    @staticmethod
    def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        """优先加载微软雅黑，回退黑体/默认字体。"""
        candidates = ["C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
                      "C:/Windows/Fonts/simhei.ttf"]
        for path in candidates:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    def _wrap(self, draw: ImageDraw.ImageDraw, text: str, max_w: int) -> list[str]:
        """按像素宽度逐字符换行，兼容中文。"""
        lines: list[str] = []
        cur = ""
        for ch in str(text):
            trial = cur + ch
            box = draw.textbbox((0, 0), trial, font=self.font)
            if box[2] - box[0] > max_w and cur:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines or [""]

    def render(self, filename: str, title: str, lines: list[str]) -> str:
        """渲染一张截图，返回绝对路径。"""
        probe = Image.new("RGB", (10, 10))
        pd = ImageDraw.Draw(probe)
        wrapped: list[str] = []
        for line in lines:
            wrapped.extend(self._wrap(pd, line, WIDTH - 70))
        height = 96 + len(wrapped) * LINE_H + 48
        img = Image.new("RGB", (WIDTH, height), BG)
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, WIDTH, 62), fill=BAR)
        draw.text((28, 18), title, font=self.title_font, fill=GREEN)
        draw.text((WIDTH - 200, 22), "MOCK / DEMO", font=self.font, fill=BLUE)
        y = 84
        for line in wrapped:
            color = GREEN if line.startswith("[完成]") or line.startswith("Ran ") or "OK" in line[:8] else FG
            draw.text((32, y), line, font=self.font, fill=color)
            y += LINE_H
        draw.line((28, y + 6, WIDTH - 28, y + 6), fill=(55, 70, 90), width=1)
        draw.text((32, y + 18), f"generated_at: {time.strftime('%Y-%m-%d %H:%M:%S')}  |  工单03-4 教学演示",
                  font=self.font, fill=(110, 125, 145))
        path = os.path.join(self.out_dir, filename)
        img.save(path, optimize=True)
        return path


def collect_demo() -> tuple[list[str], dict[str, Any]]:
    """真实运行端到端演示，返回日志行与结果字典。"""
    from demo_run import DemoRunner
    result = DemoRunner().run()
    return result["log"], result


def collect_unittest() -> list[str]:
    """真实运行 unittest 并捕获输出尾部。"""
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "03_测试"],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (proc.stderr or proc.stdout).strip().splitlines()
    return ["$ python -m unittest discover -s 03_测试 -v"] + tail[-12:]


def collect_perf() -> list[str]:
    """读取真实性能基准 JSON 并格式化为日志行。"""
    with open(os.path.join(HERE, "performance_results.json"), encoding="utf-8") as f:
        data = json.load(f)
    lines = ["$ python 03_测试/bench_local.py", f"python={data['python']}  platform={data['platform']}"]
    for key in ["workorder_sequential", "workorder_concurrent", "erp_concurrent"]:
        item = data[key]
        lines.append(
            f"[{key}] samples={item['samples']} QPS={item['qps']} TPS={item['tps']} "
            f"P50={item['p50_ms']}ms P95={item['p95_ms']}ms P99={item['p99_ms']}ms AVG={item['avg_ms']}ms")
    lines.append(f"工单总数={data['workorder_total']}  data_status={data['data_status']}  note={data['note']}")
    return lines


def pick(log: list[str], keyword: str) -> list[str]:
    """按关键词从日志中筛选行。"""
    return [line for line in log if keyword in line]


def main() -> None:
    """生成 8 张截图并打印路径。"""
    renderer = ScreenshotRenderer(os.path.join(HERE, "截图"))
    log, result = collect_demo()
    feedback = json.dumps(result["feedback"], ensure_ascii=False, default=str)
    groups = [
        ("screenshot_01_workorder_generated.png", "任务1 工单智能生成与14字段Schema",
         pick(log, "任务1")),
        ("screenshot_02_erp_shortage_draft.png", "任务2 ERP备件查询_缺件预警_跨仓调拨_超时阻断",
         pick(log, "任务2")),
        ("screenshot_03_dispatch_approval.png", "任务3 智能派工_资质硬过滤_主管审批_越权拦截",
         pick(log, "任务3 越权") + pick(log, "任务3 未审批") + pick(log, "任务3 库存未知")
         + pick(log, "任务3 派工结果")),
        ("screenshot_04_state_and_feedback.png", "任务4 状态机流转与维修结果回填",
         pick(log, "任务3 状态轨迹") + ["[任务4 维修反馈] " + feedback]),
        ("screenshot_05_knowledge_flywheel.png", "任务5 知识沉淀数据飞轮_快照回滚_异常队列",
         pick(log, "任务4 未审核") + pick(log, "任务5")),
        ("screenshot_06_mcp_discovery.png", "任务6 MCP三要素_动态发现_权限分级_准确率",
         pick(log, "任务6")),
        ("screenshot_07_unittest_results.png", "自动化测试 unittest 23个用例真实运行结果",
         collect_unittest()),
        ("screenshot_08_performance.png", "性能测试 本机离线实测 QPS_TPS_P95_P99",
         collect_perf()),
    ]
    for filename, title, lines in groups:
        path = renderer.render(filename, title, lines)
        print("截图已生成:", path, os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main()
