# -*- coding: utf-8 -*-
"""端到端截图脚本：对 03-2 演示控制台逐页截图，作为测试证据。

前置：先 `python run.py --port 8032` 启动服务。
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8032"
OUT = Path(__file__).resolve().parent.parent / "测试图片"
PAGES = [
    ("效果总览", "01_效果总览.png"),
    ("诊断控制台", "02_诊断控制台_黑话问法.png"),
    ("评测对比", "03_评测对比.png"),
    ("Badcase 复盘", "04_Badcase复盘.png"),
    ("改写与安全", "05_改写与安全.png"),
    ("缓存与延迟", "06_缓存与延迟.png"),
]


def main() -> None:
    """按导航顺序逐页截图。"""
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=1.5)
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(1800)
        for index, (nav, filename) in enumerate(PAGES):
            if index > 0:
                page.locator(".nav button", has_text=nav).click()
                page.wait_for_timeout(900)
            page.screenshot(path=str(OUT / filename), full_page=False)
            print("saved", filename)
        # 第二段控制台：设备编码问法，验证实体抽取与 ItemAlign
        page.locator(".nav button", has_text="诊断控制台").click()
        page.fill("#q", "设备编号 EJ2-A01-M-003 对应哪台设备？型号和安装地点是什么？")
        page.click("text=开始诊断")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "07_诊断控制台_设备编码问法.png"), full_page=False)
        print("saved 07_诊断控制台_设备编码问法.png")
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
