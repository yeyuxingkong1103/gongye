"""
工单05 dashboard 截图脚本（Playwright，Chromium）。

前置：质量平台已启动在 http://127.0.0.1:8038
运行：python screenshot.py
输出：测试/测试图片/*.png、console_errors.json
"""
import json
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8038"
WORKORDER = Path(__file__).resolve().parents[2]
SHOT_DIR = WORKORDER / "测试" / "测试图片"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def get_json(path: str) -> dict:
    """调用平台 API。"""
    return requests.get(BASE + path, timeout=20).json()


def capture(page, name: str, url: str, ready: str, full_page: bool = True) -> None:
    """打开页面、等待关键元素、截图。"""
    page.goto(f"{BASE}/{url}", wait_until="networkidle")
    page.wait_for_selector(ready, timeout=30000)
    page.wait_for_timeout(800)
    path = SHOT_DIR / name
    page.screenshot(path=str(path), full_page=full_page)
    print(f"已截图 {path.name}")


def main() -> None:
    """执行全部截图。"""
    traces = get_json("/api/traces?limit=5")["items"]
    badcases = get_json("/api/badcases")["items"]
    runs = get_json("/api/gate/runs")["items"]
    status_map = {r["status"]: r["report_id"] for r in runs}
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000},
                                device_scale_factor=1)
        page.on("console", lambda msg: errors.append(
            {"type": msg.type, "text": msg.text, "url": page.url})
            if msg.type in ("error", "warning") else None)
        page.on("pageerror", lambda exc: errors.append(
            {"type": "pageerror", "text": str(exc), "url": page.url}))
        capture(page, "01_监控面板.png", "#monitor", ".kpi-value")
        capture(page, "02_Trace列表.png", "#traces", "tr[data-trace]")
        capture(page, f"03_Trace详情_{traces[0]['trace_id'][:8]}.png",
                f"#trace/{traces[0]['trace_id']}", ".waterfall")
        capture(page, "04_Badcase列表.png", "#badcases", "tr[data-bc]")
        capture(page, f"05_Badcase详情_{badcases[0]['badcase_id']}.png",
                f"#badcase/{badcases[0]['badcase_id']}", ".detail-grid")
        capture(page, "06_GoldenSet.png", "#golden", "table")
        if "PASS" in status_map:
            capture(page, "07_门禁通过.png", f"#gate/{status_map['PASS']}", ".banner.PASS")
        if "FAIL" in status_map:
            capture(page, "08_门禁不通过.png", f"#gate/{status_map['FAIL']}", ".banner.FAIL")
        if "SAFETY_VETO" in status_map:
            capture(page, "09_门禁安全一票否决.png",
                    f"#gate/{status_map['SAFETY_VETO']}", ".banner.SAFETY_VETO")
        capture(page, "10_数据飞轮.png", "#flywheel", ".loop")
        page.goto(f"{BASE}/#monitor", wait_until="networkidle")
        page.wait_for_selector(".kpi-value", timeout=30000)
        page.wait_for_timeout(1000)
        page.screenshot(path=str(SHOT_DIR / "11_监控面板全页.png"), full_page=True)
        print("已截图 11_监控面板全页.png")
        browser.close()
    (Path(__file__).resolve().parent / "console_errors.json").write_text(
        json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"console 消息 {len(errors)} 条，已写入 console_errors.json")


if __name__ == "__main__":
    main()
