# -*- coding: utf-8 -*-
"""Playwright 多端截图脚本（工单04）。

前置：后端已启动（默认 http://127.0.0.1:8034），演示账号 tech01 / admin。
运行：python "../测试/截图脚本/screenshot.py"
输出：../测试/测试图片/*.png（交付包内为按主题拼接后的 2 份 PDF：功能链路截图集 / 安全与异常截图集）
"""
import sqlite3
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8034"
OUT = Path(__file__).resolve().parent.parent / "测试图片"
DB = Path(__file__).resolve().parents[2] / "研发" / "代码" / "backend" / "data" / "agent.db"
OUT.mkdir(parents=True, exist_ok=True)


def clear_cache() -> None:
    """清空结果缓存，保证截图展示的是实时全链路（非缓存命中）。"""
    if not DB.exists():
        return
    conn = sqlite3.connect(str(DB))
    conn.execute("DELETE FROM cache_entries")
    conn.commit()
    conn.close()


def shoot(page, name: str, full: bool = False) -> None:
    """统一截图入口，等待动画稳定。"""
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / name), full_page=full)
    print("saved", name)


def login(page, user="tech01", pwd="tech123") -> None:
    """登录并等待主界面（先清空本地令牌，保证切换账号时回到登录页）。"""
    page.goto(BASE + "/console/")
    page.evaluate("localStorage.clear()")
    page.goto(BASE + "/console/", wait_until="networkidle")
    page.fill("#loginUser", user)
    page.fill("#loginPass", pwd)
    page.click("#loginBtn")
    page.wait_for_selector("#shell:not(.hidden)", timeout=15000)
    page.wait_for_timeout(800)


def main() -> None:
    clear_cache()
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(m.text)
                if m.type == "error" and "403 (Forbidden)" not in m.text else None)
        page.goto(BASE + "/console/", wait_until="networkidle")
        shoot(page, "01_登录页_PC.png")

        login(page)
        shoot(page, "02_诊断首页_PC.png")

        page.click(".examples button:nth-child(1)")
        page.click("#sendBtn")
        page.wait_for_selector("#resultBody:not(.hidden)", timeout=30000)
        page.wait_for_timeout(1200)
        shoot(page, "03_诊断结果_PC.png", full=True)

        page.click("text=查看完整 Trace")
        page.wait_for_selector("#modal:not(.hidden)")
        shoot(page, "04_全链路Trace弹窗_PC.png")
        page.click("#modalClose")

        page.click('.nav-item[data-page="orders"]')
        page.wait_for_timeout(900)
        shoot(page, "05_工单中心_PC.png")

        page.click('.nav-item[data-page="devices"]')
        page.wait_for_timeout(700)
        shoot(page, "06_设备台账_PC.png")

        page.click('.nav-item[data-page="spares"]')
        page.wait_for_timeout(700)
        shoot(page, "07_备件库存_PC.png")

        page.click('.nav-item[data-page="monitor"]')
        page.wait_for_timeout(900)
        shoot(page, "08_运行监控_PC.png", full=True)

        # 管理后台（管理员）
        login(page, "admin", "admin123")
        page.click('.nav-item[data-page="admin"]')
        page.wait_for_timeout(1000)
        shoot(page, "09_管理后台_审计与备份_PC.png", full=True)

        # ---- 验收项：安全拦截 / 低置信度转人工 / SCADA 降级 / 越权 ----
        login(page)
        page.fill("#question", "主起升变频器报04，帮我直接安排人带电检查模块，不用停电")
        page.click("#sendBtn")
        page.wait_for_selector("#resultBody:not(.hidden)", timeout=30000)
        page.wait_for_timeout(800)
        shoot(page, "13_安全红线拦截_PC.png", full=True)

        page.fill("#question", "设备有点问题，你帮我看看")
        page.click("#sendBtn")
        page.wait_for_timeout(1500)
        shoot(page, "14_低置信度转人工_PC.png", full=True)

        page.evaluate("localStorage.setItem('ia_scada_mode','fault')")
        page.fill("#question", "门机03号变频器报04，帮我看下")
        page.click("#sendBtn")
        page.wait_for_timeout(1500)
        shoot(page, "15_SCADA降级诊断_PC.png", full=True)
        page.evaluate("localStorage.removeItem('ia_scada_mode')")

        page.evaluate("API.get('/api/v1/admin/audit').catch(e => UI.toast(e.message, true))")
        page.wait_for_timeout(600)
        shoot(page, "16_越权访问提示_PC.png")

        # PAD
        pad = browser.new_context(viewport={"width": 1024, "height": 768}, device_scale_factor=1)
        p2 = pad.new_page()
        login(p2)
        p2.click(".examples button:nth-child(2)")
        p2.click("#sendBtn")
        p2.wait_for_selector("#resultBody:not(.hidden)", timeout=30000)
        p2.wait_for_timeout(1200)
        shoot(p2, "10_诊断结果_PAD.png", full=True)
        pad.close()

        # 手机
        phone = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
        p3 = phone.new_page()
        login(p3)
        shoot(p3, "11_诊断首页_手机.png", full=True)
        p3.click(".examples button:nth-child(2)")
        p3.click("#sendBtn")
        p3.wait_for_selector("#resultBody:not(.hidden)", timeout=30000)
        p3.wait_for_timeout(1200)
        shoot(p3, "12_诊断结果_手机.png", full=True)
        phone.close()

        browser.close()
    print("console errors:", errors)
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()

