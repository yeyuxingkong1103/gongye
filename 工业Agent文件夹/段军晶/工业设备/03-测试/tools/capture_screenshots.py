# -*- coding: utf-8 -*-
"""
前端页面自动截图脚本（Playwright）
----------------------------------
用途：对已启动的本地服务（默认 http://127.0.0.1:8010）逐页截图，
      产出发票级测试证据，保存到 03-测试/截图 目录。

运行方式（Windows PowerShell）：
    $env:PLAYWRIGHT_BROWSERS_PATH="D:\\playwright-browsers"
    python "03-测试\\tools\\capture_screenshots.py"

说明：脚本仅做“点击 + 等待 + 截图”，不修改业务数据；诊断/检索会真实调用后端接口。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8010"
OUT_DIR = Path(r"d:\项目\工业设备\03-测试\截图")
VIEWPORT = {"width": 1600, "height": 1000}
MANIFEST: list[dict] = []


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def save(page, name: str, full_page: bool = True, selector: str | None = None) -> None:
    """保存整页或元素截图，并登记清单。"""
    path = OUT_DIR / name
    if selector:
        page.locator(selector).first.screenshot(path=str(path))
    else:
        page.screenshot(path=str(path), full_page=full_page)
    size_kb = round(path.stat().st_size / 1024, 1)
    MANIFEST.append({"file": name, "selector": selector or "page", "size_kb": size_kb})
    log(f"截图 {name} ({size_kb} KB)")


def goto_view(page, view: str, wait_ms: int = 1600) -> None:
    """点击左侧导航切换视图并等待接口渲染。"""
    page.click(f'.nav-item[data-view="{view}"]')
    page.wait_for_timeout(wait_ms)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1,
                                  locale="zh-CN")
        page = ctx.new_page()
        page.goto(BASE, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1500)
        log("首页加载完成")

        # 1. 驾驶舱
        save(page, "01-驾驶舱-总览.png")

        # 2. 故障智能诊断：输入态 + 真实诊断结果
        goto_view(page, "diagnosis", 900)
        save(page, "02-诊断-输入页.png")
        page.fill("#diag-query",
                  "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员。")
        page.click("#btn-diagnose")
        page.wait_for_selector("#diag-result .result-head", timeout=120000)
        page.wait_for_timeout(1200)
        save(page, "03-诊断-ERR04-结果总览.png")
        save(page, "04-诊断-ERR04-结果卡片.png", full_page=False, selector="#diag-result")
        # 多 Agent 编排演示
        page.evaluate("document.querySelector('#multi-agent-toggle').click()")
        page.fill("#diag-query", "PLC 从站 BF 红灯闪烁，整条线掉站，现场怎么快速定位？")
        page.click("#btn-diagnose")
        page.wait_for_timeout(12000)
        page.wait_for_selector("#diag-result .result-head", timeout=120000)
        page.wait_for_timeout(1200)
        save(page, "05-诊断-多Agent编排队列.png")
        page.evaluate("document.querySelector('#multi-agent-toggle').click()")

        # 3. 知识增强检索
        goto_view(page, "retrieval", 900)
        page.click("#btn-retrieval")
        page.wait_for_selector("#retrieval-results .result-card", timeout=60000)
        page.wait_for_timeout(900)
        save(page, "06-检索-结果总览.png")
        save(page, "07-检索-黑话改写与图谱.png", full_page=False,
             selector='#view-retrieval .grid.two-col')
        save(page, "08-检索-TopK证据分数.png", full_page=False, selector="#retrieval-results")

        # 4. 工单闭环：列表 + 四种状态详情
        goto_view(page, "workorders", 1800)
        save(page, "09-工单-列表.png")
        rows = page.locator("#wo-table tbody tr")
        total = rows.count()
        log(f"工单行数：{total}")
        for idx in range(total):
            row = rows.nth(idx)
            status = "unknown"
            try:
                status = row.locator(".badge").first.inner_text().strip()
            except Exception:
                pass
            row.click()
            page.wait_for_timeout(1000)
            safe_status = {"待审批": "待审批", "已派工": "已派工", "维修中": "维修中",
                           "待审核": "待审核", "已关闭": "已关闭"}.get(status, status)
            save(page, f"1{idx}-工单-详情-{safe_status}.png", full_page=False, selector="#wo-detail")
        save(page, "14-工单-详情-完整页.png")

        # 5. 工业知识资产四个 Tab
        goto_view(page, "knowledge", 2000)
        for i, (key, label) in enumerate([("docs", "文档台账"), ("cases", "故障案例"),
                                          ("spares", "备件主数据"), ("safety", "安全与点检")]):
            page.click(f'#kb-tabs .tab[data-kb="{key}"]')
            page.wait_for_timeout(900)
            save(page, f"1{5 + i}-知识资产-{label}.png")

        # 6. 故障知识图谱：ERR04 与 BF
        goto_view(page, "graph", 1500)
        page.fill("#graph-query", "ERR04")
        page.click("#btn-graph")
        page.wait_for_timeout(1200)
        save(page, "19-图谱-ERR04.png")
        page.fill("#graph-query", "BF")
        page.click("#btn-graph")
        page.wait_for_timeout(1200)
        save(page, "20-图谱-BF掉站.png")

        # 7. 全链路监控：Trace 列表与瀑布
        goto_view(page, "monitor", 2200)
        trace_items = page.locator("#trace-list [data-trace]")
        if trace_items.count() > 1:
            trace_items.nth(1).click()
            page.wait_for_timeout(900)
        save(page, "21-监控-Trace瀑布.png")
        save(page, "22-监控-节点耗时告警.png", full_page=False, selector="#view-monitor .grid.two-col")

        # 8. Badcase 治理：列表 + 定位弹窗
        goto_view(page, "badcase", 1600)
        save(page, "23-Badcase-治理台.png")
        locate_btns = page.locator("#badcase-table [data-bc]")
        if locate_btns.count() > 0:
            locate_btns.first.click()
            page.wait_for_timeout(1200)
            save(page, "24-Badcase-定位弹窗.png")
            page.mouse.click(8, 8)
            page.wait_for_timeout(500)

        # 9. 评测与质量门禁
        goto_view(page, "eval", 2200)
        save(page, "25-评测-门禁总览.png")
        save(page, "26-评测-指标卡.png", full_page=False, selector="#eval-metrics")
        save(page, "27-评测-安全与成本.png", full_page=False,
             selector="#view-eval .grid.two-col >> nth=1")
        save(page, "28-评测-门禁明细.png", full_page=False, selector="#eval-gate-checks")

        # 10. 响应式（平板宽度）驾驶舱
        mobile_ctx = browser.new_context(viewport={"width": 820, "height": 1180},
                                         device_scale_factor=1, locale="zh-CN")
        mpage = mobile_ctx.new_page()
        mpage.goto(BASE + "/#dashboard", wait_until="networkidle", timeout=60000)
        mpage.wait_for_timeout(1800)
        mpath = OUT_DIR / "29-驾驶舱-响应式820.png"
        mpage.screenshot(path=str(mpath), full_page=True)
        MANIFEST.append({"file": mpath.name, "selector": "page", "size_kb": round(mpath.stat().st_size / 1024, 1)})
        log(f"截图 {mpath.name}")
        mobile_ctx.close()

        browser.close()

    manifest_path = OUT_DIR / "截图清单.json"
    manifest_path.write_text(json.dumps({"base_url": BASE, "count": len(MANIFEST),
                                         "items": MANIFEST}, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    log(f"完成，共 {len(MANIFEST)} 张，清单：{manifest_path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"截图失败：{exc}", file=sys.stderr)
        raise
