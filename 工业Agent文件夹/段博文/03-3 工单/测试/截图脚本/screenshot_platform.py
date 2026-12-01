"""03-3 平台截图脚本：截取诊断前首页、完整诊断结果、JSON 弹窗等证据图片。"""
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(r"D:\Homework\tests\工单\工业Agent工单成品\03-3 工单\测试\测试图片")
URL = "http://127.0.0.1:8023/"


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1680, "height": 1050}, device_scale_factor=1)
        await page.goto(URL, wait_until="networkidle")
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(OUT / "01_诊断平台首页.png"), full_page=True)

        # 执行诊断
        await page.click("#runBtn")
        await page.wait_for_function("document.querySelector('#resultTag').textContent.includes('置信度')", timeout=30000)
        await page.wait_for_timeout(1500)
        await page.screenshot(path=str(OUT / "02_ERR04完整诊断结果.png"), full_page=True)

        # JSON 弹窗
        await page.get_by_text("查看 JSON", exact=True).click()
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(OUT / "03_结构化诊断JSON.png"))
        await page.get_by_text("关闭", exact=True).click()

        # 多 Agent 模式
        await page.select_option("#mode", "multi")
        await page.click("#runBtn")
        await page.wait_for_timeout(4000)
        await page.screenshot(path=str(OUT / "04_多Agent交接.png"), full_page=True)

        # 低置信度：SCADA 关闭 + 单 Agent
        await page.select_option("#mode", "single")
        await page.select_option("#scadaMode", "off")
        await page.fill("#query", "主起升变频器跳红灯04，现场SCADA看不到数据，能直接判断是IGBT坏了吗")
        await page.click("#runBtn")
        await page.wait_for_timeout(4500)
        await page.screenshot(path=str(OUT / "05_低置信度转人工审核.png"), full_page=True)

        # SCADA 故障降级
        await page.select_option("#scadaMode", "fault")
        await page.fill("#query", "主起升变频器报04，SCADA接口超时，先按历史案例给参考结论")
        await page.click("#runBtn")
        await page.wait_for_timeout(4500)
        await page.screenshot(path=str(OUT / "06_SCADA超时降级.png"), full_page=True)

        await browser.close()
        print("screenshots saved", [p.name for p in OUT.glob("*.png")])


if __name__ == "__main__":
    asyncio.run(main())
