"""03-4 补充截图：ERP 异常阻断、越权审计、知识回滚、MCP 写操作拦截、ERP 查询。"""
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
        await page.wait_for_timeout(800)

        # 1. 造一条 ERP 异常（UNKNOWN）的工单，展示阻断派工
        wo_id = await page.evaluate("""async () => {
            const r = await fetch('/api/v1/workorders/from-diagnosis', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({use_sample: true, scenario: 'fail'})
            });
            const j = await r.json();
            return j.data ? j.data.workorder_id : null;
        }""")
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(800)
        if wo_id:
            await page.evaluate(f"selectOrder('{wo_id}')")
            await page.wait_for_timeout(700)
        await page.screenshot(path=str(OUT / "11_ERP异常阻断派工.png"), full_page=True)

        # 2. 越权派工 → 审计告警
        if wo_id:
            await page.evaluate(f"""async () => {{
                await fetch('/api/v1/workorders/{wo_id}/dispatch', {{
                    method: 'POST',
                    headers: {{'Content-Type': 'application/json', 'X-Role': 'technician'}},
                    body: JSON.stringify({{technician_id: 'T-001', reviewer: '越权测试'}})
                }});
            }}""")
        await page.evaluate("showSecurity()")
        await page.wait_for_timeout(800)
        await page.screenshot(path=str(OUT / "12_越权告警审计.png"))
        await page.evaluate("closeModal()")

        # 3. 知识版本与回滚
        await page.evaluate("showKnowledge()")
        await page.wait_for_timeout(800)
        await page.screenshot(path=str(OUT / "13_知识版本与回滚.png"))
        await page.evaluate("closeModal()")

        # 4. MCP 写操作未授权拦截
        await page.evaluate("showTools()")
        await page.wait_for_timeout(600)
        await page.fill("#toolQuery", "帮我创建工单并派给王强")
        await page.get_by_role("button", name="动态选择并调用").click()
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(OUT / "14_MCP写操作审批拦截.png"))
        await page.evaluate("closeModal()")

        # 5. ERP 库存查询结果
        await page.evaluate("showERP()")
        await page.wait_for_timeout(400)
        await page.get_by_role("button", name="查询", exact=True).click()
        await page.wait_for_timeout(900)
        await page.screenshot(path=str(OUT / "15_ERP库存查询.png"))

        await browser.close()
        print("03-4 extra screenshots saved, fail order:", wo_id)


if __name__ == "__main__":
    asyncio.run(main())
