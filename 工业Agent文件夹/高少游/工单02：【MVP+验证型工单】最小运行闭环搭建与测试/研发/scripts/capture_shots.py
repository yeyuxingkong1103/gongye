# -*- coding: utf-8 -*-
'''用 Playwright 截取 web/demo 下的演示页面。'''
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output" / "shots"

def main():
    pages = sorted((ROOT / "web" / "demo").glob("*.html"))
    OUT.mkdir(parents=True, exist_ok=True)
    if not pages:
        print("no demo pages; run gen_ui first")
        return
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        for f in pages:
            pg.goto(f.as_uri())
            pg.wait_for_timeout(280)
            dst = OUT / (f.stem + ".png")
            pg.screenshot(path=str(dst), full_page=False)
            print("shot", dst.name)
        b.close()

if __name__ == "__main__":
    main()
