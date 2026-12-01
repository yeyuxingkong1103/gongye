# -*- coding: utf-8 -*-
"""端到端截图脚本：启动后的演示站点逐页截图，作为测试证据。"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8031"
OUT = Path(__file__).resolve().parent.parent / "测试图片"


def main() -> None:
    """按导航顺序截取 6 张关键页面。"""
    OUT.mkdir(parents=True, exist_ok=True)
    pages = [("平台总览", "01_知识工程平台总览.png"), ("资产与解析", "02_资产台账与解析.png"),
             ("多模态识别", "03_图纸与跨页表格识别.png"), ("知识抽取", "04_故障知识抽取.png"),
             ("切块与评测", "05_三方案Hit3对比.png"), ("知识图谱", "06_故障知识图谱.png"),
             ("质量与复核", "07_质量校验与复核.png")]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=1.5)
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(1200)
        for idx, (nav, filename) in enumerate(pages):
            if idx > 0:
                page.locator(".nav button", has_text=nav).click()
                page.wait_for_timeout(900)
            if nav == "知识图谱":
                page.wait_for_timeout(800)
            page.screenshot(path=str(OUT / filename), full_page=False)
            print("saved", filename)
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
