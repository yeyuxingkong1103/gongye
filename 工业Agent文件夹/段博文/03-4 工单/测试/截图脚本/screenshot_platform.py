"""03-4 智能运维工单平台截图脚本：建单、派工、反馈、审核、知识飞轮、MCP 工具。"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(r"D:\Homework\tests\工单\工业Agent工单成品\03-4 工单\测试\测试图片")
URL = "http://127.0.0.1:8024/"


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1680, "height": 1080})
        await page.goto(URL, wait_until="networkidle")
        await page.wait_for_timeout(1000)
        await page.screenshot(path=str(OUT / "01_工单平台首页.png"), full_page=True)

        # 承接 03-3 诊断样例
        await page.get_by_role("button", name="承接 03-3 诊断样例").click()
        await page.wait_for_timeout(1800)
        await page.screenshot(path=str(OUT / "02_工单详情_备件与派工.png"), full_page=True)

        # 派工审批弹窗
        await page.get_by_role("button", name="主管审批派工").click()
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(OUT / "03_派工审批弹窗.png"))
        await page.get_by_role("button", name="确认派工").click()
        await page.wait_for_timeout(2000)
        await page.screenshot(path=str(OUT / "04_已派工与EAM同步.png"), full_page=True)

        # 维修反馈
        await page.get_by_role("button", name="提交维修反馈").click()
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(OUT / "05_维修反馈录入.png"))
        await page.get_by_role("button", name="提交反馈").click()
        await page.wait_for_timeout(1800)
        await page.screenshot(path=str(OUT / "06_待专家审核.png"), full_page=True)

        # 专家审核 → 知识发布
        await page.get_by_role("button", name="专家审核").click()
        await page.wait_for_timeout(500)
        await page.get_by_role("button", name="提交审核").click()
        await page.wait_for_timeout(2200)
        await page.screenshot(path=str(OUT / "07_知识飞轮版本.png"))
        await page.evaluate("closeModal()")
        await page.wait_for_timeout(300)

        # MCP 工具动态发现
        await page.get_by_role("button", name="MCP 动态发现").click()
        await page.wait_for_timeout(800)
        await page.screenshot(path=str(OUT / "08_MCP工具动态发现.png"))
        await page.get_by_role("button", name="动态选择并调用").click()
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(OUT / "09_MCP工具调用结果.png"))
        await page.get_by_role("button", name="与硬编码对比").click()
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(OUT / "10_工具路由对比.png"))

        await browser.close()
        print("saved", [p.name for p in OUT.glob("*.png")])


asyncio.run(main())
